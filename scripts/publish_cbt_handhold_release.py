#!/usr/bin/env python3
"""Publish a validated CorridorKey handhold release through CBT Asset Manager.

The script is deliberately conservative: dry-run is the default, publication
requires an exact release-id confirmation, every local file is SHA-256 checked,
and the database binding is read back after each upload. Progress is persisted
on NAS so an interrupted run can resume without re-uploading completed items.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


CHARACTER_ID_RE = re.compile(r"^[A-Za-z0-9_-]+$")


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        while chunk := stream.read(4 * 1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


def write_json_atomic(path: Path, payload: dict[str, Any], mode: int = 0o600) -> None:
    temporary = path.with_name(f".{path.name}.tmp-{os.getpid()}")
    temporary.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    os.chmod(temporary, mode)
    os.replace(temporary, path)


def mysql_lines(mysql_config: Path, sql: str) -> list[str]:
    completed = subprocess.run(
        [
            "mysql",
            f"--defaults-extra-file={mysql_config}",
            "--batch",
            "--skip-column-names",
            "--raw",
            "-e",
            sql,
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    return completed.stdout.splitlines()


def current_binding(mysql_config: Path, character_id: str) -> dict[str, Any] | None:
    if not CHARACTER_ID_RE.fullmatch(character_id):
        raise RuntimeError(f"unsafe character id: {character_id!r}")
    sql = f"""
SELECT JSON_OBJECT(
  'id', id,
  'character_id', character_id,
  'pose_id', pose_id,
  'asset_type', asset_type,
  'interaction_key', interaction_key,
  'file_path', file_path,
  'web_path', web_path,
  'oss_url', oss_url,
  'updated_at', updated_at,
  'generation_extras', generation_extras
)
FROM character_assets
WHERE character_id = '{character_id}'
  AND asset_type = 'interaction_video'
  AND interaction_key = 'hold_hand'
ORDER BY id;
"""
    rows = [json.loads(line) for line in mysql_lines(mysql_config, sql)]
    if len(rows) > 1:
        raise RuntimeError(f"duplicate current bindings for {character_id}: {len(rows)}")
    return rows[0] if rows else None


def validate_item(item: dict[str, Any]) -> tuple[Path, str]:
    character_id = str(item.get("target_character_id") or "")
    if not CHARACTER_ID_RE.fullmatch(character_id):
        raise RuntimeError(f"invalid target character id: {character_id!r}")
    path = Path(str(item.get("asset_path") or ""))
    if not path.is_file():
        raise RuntimeError(f"missing packed MP4: {path}")
    expected_bytes = int(item.get("bytes") or 0)
    if path.stat().st_size != expected_bytes:
        raise RuntimeError(f"size mismatch for {path}")
    expected_sha256 = str(item.get("sha256") or "")
    actual_sha256 = sha256_file(path)
    if actual_sha256 != expected_sha256:
        raise RuntimeError(f"SHA-256 mismatch for {path}")
    expected_web_path = (
        f"/assets/content/sha256/{expected_sha256[:2]}/{expected_sha256}.mp4"
    )
    return path, expected_web_path


def head_object(url: str, expected_bytes: int, attempts: int = 5) -> dict[str, Any]:
    import requests

    last_error = ""
    for attempt in range(1, attempts + 1):
        try:
            response = requests.head(url, allow_redirects=True, timeout=30)
            if response.status_code in {200, 206}:
                length = response.headers.get("Content-Length")
                if length and int(length) != expected_bytes:
                    raise RuntimeError(
                        f"Content-Length {length} does not match {expected_bytes}"
                    )
                return {
                    "status_code": response.status_code,
                    "content_length": int(length) if length else None,
                    "checked_at": utc_now(),
                }
            last_error = f"HTTP {response.status_code}"
        except Exception as exc:  # noqa: BLE001 - include network failure in audit record
            last_error = str(exc)
        if attempt < attempts:
            time.sleep(min(2**attempt, 8))
    raise RuntimeError(f"OSS/CDN HEAD verification failed: {last_error}")


def load_progress(path: Path, release_id: str) -> dict[str, Any]:
    if not path.exists():
        return {
            "format": "corridorkey-cbt-handhold-publication-progress.v1",
            "release_id": release_id,
            "started_at": utc_now(),
            "updated_at": utc_now(),
            "items": {},
        }
    payload = json.loads(path.read_text(encoding="utf-8"))
    if payload.get("release_id") != release_id:
        raise RuntimeError("progress file belongs to a different release")
    return payload


def publish(args: argparse.Namespace) -> dict[str, Any]:
    release_root = args.release_root.resolve()
    plan_path = release_root / "publication_plan.json"
    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    release_id = str(plan.get("release_id") or "")
    items = list(plan.get("items") or [])
    if plan.get("validation_errors"):
        raise RuntimeError("publication plan contains validation errors")
    if int(plan.get("item_count") or 0) != len(items) or not items:
        raise RuntimeError("publication plan item count is inconsistent")
    targets = [str(item.get("target_character_id") or "") for item in items]
    if len(targets) != len(set(targets)):
        raise RuntimeError("publication plan contains duplicate target characters")
    if args.apply and args.confirm != release_id:
        raise RuntimeError(f"--confirm must exactly equal {release_id!r}")

    validated: list[tuple[dict[str, Any], Path, str]] = []
    for item in items:
        path, expected_web_path = validate_item(item)
        validated.append((item, path, expected_web_path))

    if not args.apply:
        return {
            "mode": "dry-run",
            "release_id": release_id,
            "item_count": len(validated),
            "total_bytes": sum(path.stat().st_size for _, path, _ in validated),
            "integrity_errors": [],
        }

    args.asset_manager_root = args.asset_manager_root.resolve()
    sys.path.insert(0, str(args.asset_manager_root))
    import requests
    from asset_manager import auth

    session = requests.Session()
    # Send the signed human session cookie explicitly.  A domain-less cookie
    # stored in RequestsCookieJar is not emitted consistently by the older
    # requests/http.cookiejar stack on CBT when posting to 127.0.0.1.
    auth_headers = {
        "Cookie": (
            f"{auth.AUTH_SESSION_COOKIE}="
            f"{auth.make_auth_token(auth.AUTH_USERNAME)}"
        )
    }
    progress_path = release_root / "publication_progress.json"
    progress = load_progress(progress_path, release_id)
    completed = progress["items"]

    for index, (item, asset_path, expected_web_path) in enumerate(validated, start=1):
        clip_id = str(item["clip_id"])
        character_id = str(item["target_character_id"])
        existing_progress = completed.get(clip_id) or {}
        binding = current_binding(args.mysql_config, character_id)
        if (
            existing_progress.get("status") in {"published", "already_current"}
            and binding
            and binding.get("web_path") == expected_web_path
        ):
            print(f"[{index}/{len(validated)}] resume-ok {clip_id}", flush=True)
            continue

        previous_binding = item.get("previous_binding") or {}
        previous_web_path = str(previous_binding.get("web_path") or "")
        if (
            binding
            and binding.get("web_path") != expected_web_path
            and previous_web_path
            and binding.get("web_path") != previous_web_path
        ):
            raise RuntimeError(
                f"CBT binding drifted after release planning for {clip_id}: "
                f"expected previous {previous_web_path!r}, got {binding.get('web_path')!r}"
            )

        operation = "already_current"
        response_payload: dict[str, Any] | None = None
        if not binding or binding.get("web_path") != expected_web_path:
            operation = "published"
            with asset_path.open("rb") as stream:
                response = session.post(
                    f"{args.service_url.rstrip('/')}/api/assets/replace",
                    headers=auth_headers,
                    data={
                        "character_id": character_id,
                        "slot_key": args.slot_key,
                    },
                    files={"file": (asset_path.name, stream, "video/mp4")},
                    timeout=(15, args.upload_timeout),
                )
            try:
                response_payload = response.json()
            except ValueError:
                response_payload = {"error": response.text[:500]}
            if response.status_code != 200 or not response_payload.get("ok"):
                completed[clip_id] = {
                    "status": "failed",
                    "character_id": character_id,
                    "http_status": response.status_code,
                    "response": response_payload,
                    "updated_at": utc_now(),
                }
                progress["updated_at"] = utc_now()
                write_json_atomic(progress_path, progress)
                raise RuntimeError(
                    f"Asset Manager upload failed for {clip_id}: HTTP {response.status_code}"
                )
            if response_payload.get("web_path") != expected_web_path:
                raise RuntimeError(
                    f"Asset Manager returned an unexpected web path for {clip_id}"
                )

        binding = current_binding(args.mysql_config, character_id)
        if not binding or binding.get("web_path") != expected_web_path:
            raise RuntimeError(f"CBT database readback failed for {clip_id}")
        oss_url = str(binding.get("oss_url") or "")
        if not oss_url:
            raise RuntimeError(f"CBT database has no OSS URL for {clip_id}")
        head = head_object(oss_url, int(item["bytes"]))
        completed[clip_id] = {
            "status": operation,
            "character_id": character_id,
            "sha256": item["sha256"],
            "bytes": item["bytes"],
            "binding": binding,
            "head": head,
            "updated_at": utc_now(),
        }
        progress["updated_at"] = utc_now()
        write_json_atomic(progress_path, progress)
        print(f"[{index}/{len(validated)}] {operation} {clip_id}", flush=True)

    final_items = []
    for item in items:
        result = completed.get(str(item["clip_id"])) or {}
        if result.get("status") not in {"published", "already_current"}:
            raise RuntimeError(f"publication is incomplete: {item['clip_id']}")
        final_items.append(
            {
                **item,
                "published_status": result["status"],
                "new_binding": result["binding"],
                "head_verification": result["head"],
            }
        )
    binding_manifest = {
        "format": "corridorkey-cbt-handhold-binding-manifest.v1",
        "release_id": release_id,
        "published_at": utc_now(),
        "cbt_bucket": plan.get("cbt_bucket"),
        "slot_key": args.slot_key,
        "item_count": len(final_items),
        "items": final_items,
    }
    binding_path = release_root / "cbt_binding_manifest.json"
    if binding_path.exists():
        existing = json.loads(binding_path.read_text(encoding="utf-8"))
        if (
            existing.get("release_id") != release_id
            or int(existing.get("item_count") or 0) != len(final_items)
            or existing.get("items") != final_items
        ):
            raise RuntimeError("existing binding manifest does not match CBT readback")
        binding_manifest = existing
    else:
        write_json_atomic(binding_path, binding_manifest, mode=0o444)
    progress["completed_at"] = utc_now()
    progress["updated_at"] = utc_now()
    write_json_atomic(progress_path, progress, mode=0o444)
    return {
        "mode": "apply",
        "release_id": release_id,
        "item_count": len(final_items),
        "binding_manifest": str(binding_path),
    }


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--release-root", type=Path, required=True)
    parser.add_argument("--asset-manager-root", type=Path, required=True)
    parser.add_argument("--mysql-config", type=Path, required=True)
    parser.add_argument("--service-url", default="http://127.0.0.1:8192")
    parser.add_argument("--slot-key", default="motion.hold_hand.android")
    parser.add_argument("--upload-timeout", type=int, default=300)
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--confirm", default="")
    return parser.parse_args()


def main() -> int:
    print(json.dumps(publish(parse_args()), ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
