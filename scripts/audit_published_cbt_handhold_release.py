#!/usr/bin/env python3
"""Independently audit a published CBT handhold release against DB and CDN."""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import requests


SAFE_ID_RE = re.compile(r"^[A-Za-z0-9_-]+$")
CONTENT_PATH_RE = re.compile(
    r"/assets/content/sha256/[0-9a-f]{2}/([0-9a-f]{64})\.mp4(?:\?.*)?$"
)


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def mysql_json_rows(mysql_config: Path, sql: str) -> list[dict[str, Any]]:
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
    return [json.loads(line) for line in completed.stdout.splitlines() if line]


def quoted_ids(values: list[str]) -> str:
    if not values or any(not SAFE_ID_RE.fullmatch(value) for value in values):
        raise RuntimeError("unsafe or empty identifier list")
    return ",".join(f"'{value}'" for value in values)


def sha_from_path(value: str) -> str:
    match = CONTENT_PATH_RE.search(value)
    return match.group(1) if match else ""


def write_json_atomic(path: Path, payload: dict[str, Any]) -> None:
    temporary = path.with_name(f".{path.name}.tmp-{os.getpid()}")
    temporary.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    os.chmod(temporary, 0o444)
    os.replace(temporary, path)


def audit(args: argparse.Namespace) -> dict[str, Any]:
    root = args.release_root.resolve()
    plan = json.loads((root / "publication_plan.json").read_text(encoding="utf-8"))
    binding_manifest = json.loads(
        (root / "cbt_binding_manifest.json").read_text(encoding="utf-8")
    )
    items = list(plan.get("items") or [])
    expected_items = int(plan.get("item_count") or 0)
    if (
        expected_items <= 0
        or len(items) != expected_items
        or int(binding_manifest.get("item_count") or 0) != expected_items
    ):
        raise RuntimeError("publication plan and binding manifest item counts are inconsistent")

    targets = [str(item["target_character_id"]) for item in items]
    target_sql = quoted_ids(targets)
    db_rows = mysql_json_rows(
        args.mysql_config,
        f"""
SELECT JSON_OBJECT(
  'id', id,
  'character_id', character_id,
  'web_path', web_path,
  'oss_url', oss_url
)
FROM character_assets
WHERE character_id IN ({target_sql})
  AND asset_type = 'interaction_video'
  AND interaction_key = 'hold_hand'
ORDER BY character_id, id;
""",
    )
    db_by_character: dict[str, list[dict[str, Any]]] = {}
    for row in db_rows:
        db_by_character.setdefault(str(row["character_id"]), []).append(row)

    mapping_rows = mysql_json_rows(
        args.mysql_config,
        f"""
SELECT JSON_OBJECT(
  'source_character_id', source_character_id,
  'target_character_id', target_character_id,
  'source_project_id', source_project_id,
  'active', active
)
FROM asset_manager_source_characters
WHERE target_character_id IN ({target_sql})
ORDER BY target_character_id;
""",
    )
    mappings = {
        (str(row["source_character_id"]), str(row["target_character_id"]))
        for row in mapping_rows
        if int(row.get("active") or 0) == 1
    }

    audit_items: list[dict[str, Any]] = []
    failures: list[dict[str, Any]] = []
    for item in items:
        target = str(item["target_character_id"])
        source = str(item["source_character_id"])
        project = str(item["project_id"])
        expected_sha = str(item["sha256"])
        rows = db_by_character.get(target, [])
        db_sha = sha_from_path(str(rows[0].get("web_path") or "")) if len(rows) == 1 else ""
        # publication_plan.project_id is the formal CBT project.  The mapping
        # table's source_project_id names the upstream creation project, so the
        # stable runtime identity check is the active source/target pair.
        mapping_ok = (source, target) in mappings
        cdn_status = None
        cdn_length = None
        cdn_ok = False
        if len(rows) == 1 and db_sha == expected_sha:
            response = requests.head(
                str(rows[0].get("oss_url") or ""),
                allow_redirects=True,
                timeout=30,
            )
            cdn_status = response.status_code
            length = response.headers.get("Content-Length")
            cdn_length = int(length) if length else None
            cdn_ok = response.status_code in {200, 206} and (
                cdn_length is None or cdn_length == int(item["bytes"])
            )
        ok = len(rows) == 1 and db_sha == expected_sha and mapping_ok and cdn_ok
        result = {
            "clip_id": item["clip_id"],
            "character_name": item["character_name"],
            "project_id": project,
            "source_character_id": source,
            "target_character_id": target,
            "expected_sha256": expected_sha,
            "db_row_count": len(rows),
            "db_sha256": db_sha,
            "mapping_ok": mapping_ok,
            "cdn_status": cdn_status,
            "cdn_content_length": cdn_length,
            "cdn_ok": cdn_ok,
            "ok": ok,
        }
        audit_items.append(result)
        if not ok:
            failures.append(result)

    total_rows = mysql_json_rows(
        args.mysql_config,
        """
SELECT JSON_OBJECT('count', COUNT(*))
FROM character_assets
WHERE asset_type = 'interaction_video'
  AND interaction_key = 'hold_hand';
""",
    )
    payload = {
        "format": "corridorkey-cbt-handhold-final-audit.v2",
        "release_id": plan["release_id"],
        "audited_at": utc_now(),
        "expected_items": len(items),
        "database_matched": sum(item["db_sha256"] == item["expected_sha256"] for item in audit_items),
        "mapping_matched": sum(item["mapping_ok"] for item in audit_items),
        "cdn_matched": sum(item["cdn_ok"] for item in audit_items),
        "total_cbt_handhold_rows": int(total_rows[0]["count"]),
        "release_items": len(items),
        "rows_outside_release_scope": int(total_rows[0]["count"]) - len(items),
        "failed": len(failures),
        "failures": failures,
        "items": audit_items,
    }
    if failures:
        raise RuntimeError(json.dumps(payload, ensure_ascii=False))
    write_json_atomic(root / "cbt_final_audit.json", payload)
    return payload


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--release-root", type=Path, required=True)
    parser.add_argument("--mysql-config", type=Path, required=True)
    return parser.parse_args()


if __name__ == "__main__":
    result = audit(parse_args())
    print(
        json.dumps(
            {key: value for key, value in result.items() if key != "items"},
            ensure_ascii=False,
            indent=2,
        )
    )
