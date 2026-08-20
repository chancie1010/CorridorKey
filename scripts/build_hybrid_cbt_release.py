#!/usr/bin/env python3
"""Create a self-contained NAS release and CBT publication plan for Hybrid RGB."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


RUNTIME_FILES = (
    "main_video_alpha_packed_corridorkey.mp4",
    "main_video_alpha_animation_corridorkey.webp",
    "frame_001_corridorkey.webp",
    "residual_green_score.json",
    "manifest.json",
    "hybrid_manifest.json",
)


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        while chunk := stream.read(4 * 1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


def write_new_json(path: Path, payload: dict[str, Any]) -> None:
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    descriptor = os.open(path, flags, 0o444)
    with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
        json.dump(payload, stream, ensure_ascii=False, indent=2)
        stream.write("\n")


def load_previous_bindings(
    release_roots: list[Path],
) -> tuple[dict[str, dict[str, Any]], dict[str, dict[str, Any]]]:
    """Index prior bindings by both clip and formal CBT character identity.

    A newly generated source may have a new clip id even though it replaces the
    same formal character.  The character index keeps that normal replacement
    case reproducible while the clip index remains compatible with old plans.
    """

    by_clip: dict[str, dict[str, Any]] = {}
    by_character: dict[str, dict[str, Any]] = {}
    for release_root in release_roots:
        payload = json.loads((release_root / "cbt_binding_manifest.json").read_text(encoding="utf-8"))
        for item in payload.get("items") or []:
            clip_id = str(item["clip_id"])
            binding = item.get("new_binding")
            if binding:
                by_clip[clip_id] = binding
                character_id = str(
                    item.get("target_character_id")
                    or item.get("character_id")
                    or binding.get("character_id")
                    or ""
                )
                if character_id:
                    existing = by_character.get(character_id)
                    if existing and existing.get("web_path") != binding.get("web_path"):
                        raise RuntimeError(
                            f"conflicting previous bindings for character {character_id}"
                        )
                    by_character[character_id] = binding
    return by_clip, by_character


def build(args: argparse.Namespace) -> dict[str, Any]:
    if args.release_root.exists():
        raise FileExistsError(f"release root already exists: {args.release_root}")
    audit = json.loads(args.audit.read_text(encoding="utf-8"))
    items = list(audit.get("items") or [])
    if len(items) != int(audit.get("expected_formal_assets") or 0):
        raise RuntimeError("formal audit item count is inconsistent")
    previous_by_clip, previous_by_character = load_previous_bindings(args.previous_release_root)
    previous: dict[str, dict[str, Any]] = {}
    for item in items:
        clip_id = str(item["clip_id"])
        character_id = str(item["character_id"])
        binding = previous_by_character.get(character_id) or previous_by_clip.get(clip_id)
        if binding:
            previous[clip_id] = binding
    missing_previous = sorted(str(item["clip_id"]) for item in items if str(item["clip_id"]) not in previous)
    if missing_previous:
        raise RuntimeError(f"missing previous CBT bindings for: {missing_previous}")

    args.release_root.mkdir(parents=True, mode=0o755)
    assets_root = args.release_root / "assets"
    assets_root.mkdir(mode=0o755)
    plan_items: list[dict[str, Any]] = []
    manifest_items: list[dict[str, Any]] = []
    total_bytes = 0

    for audit_item in items:
        clip_id = str(audit_item["clip_id"])
        source_dir = args.output_root / clip_id / args.variant
        target_dir = assets_root / clip_id
        target_dir.mkdir(mode=0o755)
        files: dict[str, dict[str, Any]] = {}
        for name in RUNTIME_FILES:
            source = source_dir / name
            if not source.is_file() or source.stat().st_size <= 0:
                raise RuntimeError(f"missing Hybrid RGB runtime file: {source}")
            target = target_dir / name
            shutil.copy2(source, target)
            digest = sha256_file(target)
            if digest != sha256_file(source):
                raise RuntimeError(f"copy verification failed: {source}")
            os.chmod(target, 0o444)
            files[name] = {"bytes": target.stat().st_size, "sha256": digest}
            total_bytes += target.stat().st_size

        packed = target_dir / RUNTIME_FILES[0]
        packed_info = files[RUNTIME_FILES[0]]
        plan_items.append(
            {
                "clip_id": clip_id,
                "source_character_id": audit_item.get("source_character_id"),
                "target_character_id": audit_item["character_id"],
                "character_name": audit_item.get("character_name"),
                "project_id": audit_item.get("project_id"),
                "asset_path": str(packed),
                "sha256": packed_info["sha256"],
                "bytes": packed_info["bytes"],
                "previous_binding": previous[clip_id],
            }
        )
        manifest_items.append(
            {
                "clip_id": clip_id,
                "character_id": audit_item["character_id"],
                "character_name": audit_item.get("character_name"),
                "source_dir": str(source_dir),
                "files": files,
            }
        )

    plan = {
        "format": "corridorkey-cbt-handhold-publication-plan.v1",
        "created_at": datetime.now(timezone.utc).isoformat(),
        "release_id": args.release_id,
        "cbt_bucket": "tzd-ali-sh-prod-all-oss",
        "slot_key": "motion.hold_hand.android",
        "item_count": len(plan_items),
        "items": plan_items,
        "validation_errors": [],
    }
    manifest = {
        "format": "corridorkey-hybrid-cbt-release.v1",
        "created_at": datetime.now(timezone.utc).isoformat(),
        "release_id": args.release_id,
        "variant": args.variant,
        "runtime_contract": "straight RGB left + unchanged CorridorKey Alpha right",
        "packed_crf": 10,
        "item_count": len(manifest_items),
        "file_count": len(manifest_items) * len(RUNTIME_FILES),
        "total_bytes": total_bytes,
        "items": manifest_items,
    }
    write_new_json(args.release_root / "publication_plan.json", plan)
    write_new_json(args.release_root / "release_manifest.json", manifest)
    inventory_target = args.release_root / "source_formal_inventory.json"
    shutil.copy2(args.audit, inventory_target)
    os.chmod(inventory_target, 0o444)
    publisher_target = args.release_root / "publish_cbt_handhold_release.py"
    shutil.copy2(args.publisher_script, publisher_target)
    os.chmod(publisher_target, 0o444)
    audit_target = args.release_root / "audit_published_cbt_handhold_release.py"
    shutil.copy2(args.audit_script, audit_target)
    os.chmod(audit_target, 0o444)
    return {
        "release_id": args.release_id,
        "release_root": str(args.release_root),
        "item_count": len(plan_items),
        "file_count": manifest["file_count"],
        "total_bytes": total_bytes,
    }


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--audit", type=Path, required=True)
    parser.add_argument("--output-root", type=Path, required=True)
    parser.add_argument("--variant", default="corridorkey_hybrid_rgb_v1")
    parser.add_argument("--release-root", type=Path, required=True)
    parser.add_argument("--release-id", required=True)
    parser.add_argument("--previous-release-root", type=Path, action="append", required=True)
    parser.add_argument(
        "--publisher-script",
        type=Path,
        default=Path(__file__).with_name("publish_cbt_handhold_release.py"),
    )
    parser.add_argument(
        "--audit-script",
        type=Path,
        default=Path(__file__).with_name("audit_published_cbt_handhold_release.py"),
    )
    return parser.parse_args()


def main() -> int:
    print(json.dumps(build(parse_args()), ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
