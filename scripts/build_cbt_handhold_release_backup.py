#!/usr/bin/env python3
"""Build an independent NAS backup for a CBT handhold-video release."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


RUNTIME_FILES = (
    "main_video_alpha_packed_corridorkey.mp4",
    "main_video_alpha_animation_corridorkey.webp",
    "frame_001_corridorkey.webp",
    "residual_green_score.json",
    "manifest.json",
)
SOURCE_CHARACTER_RE = re.compile(r"^hold_hand_([0-9a-f]{32})_20260730$")


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        while chunk := stream.read(4 * 1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


def load_clip_ids(summary_path: Path) -> tuple[dict[str, Any], list[str]]:
    summary = json.loads(summary_path.read_text(encoding="utf-8"))
    if summary.get("status") != "complete" or int(summary.get("failure_count") or 0) != 0:
        raise RuntimeError("batch summary is not a successful complete release")
    entries = list(summary.get("completed") or []) + list(summary.get("skipped") or [])
    clip_ids = sorted(str(entry.get("clip_id") or "").strip() for entry in entries)
    if not clip_ids or any(not clip_id for clip_id in clip_ids):
        raise RuntimeError("batch summary contains an empty clip id")
    if len(clip_ids) != len(set(clip_ids)):
        raise RuntimeError("batch summary contains duplicate clip ids")
    expected_total = int(summary.get("total") or 0)
    if len(clip_ids) != expected_total:
        raise RuntimeError(f"expected {expected_total} clips, found {len(clip_ids)}")
    return summary, clip_ids


def probe_video(path: Path) -> dict[str, Any]:
    completed = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-select_streams",
            "v:0",
            "-show_entries",
            "stream=codec_name,width,height,sample_aspect_ratio,display_aspect_ratio,r_frame_rate",
            "-show_entries",
            "format=duration",
            "-of",
            "json",
            str(path),
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    payload = json.loads(completed.stdout)
    stream = (payload.get("streams") or [{}])[0]
    media_format = payload.get("format") or {}
    return {
        "codec": stream.get("codec_name"),
        "width": int(stream.get("width") or 0),
        "height": int(stream.get("height") or 0),
        "sample_aspect_ratio": stream.get("sample_aspect_ratio"),
        "display_aspect_ratio": stream.get("display_aspect_ratio"),
        "frame_rate": stream.get("r_frame_rate"),
        "duration_seconds": round(float(media_format.get("duration") or 0), 3),
    }


def copy_verified(source: Path, destination: Path, expected_sha256: str) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    if destination.exists():
        if sha256_file(destination) != expected_sha256:
            raise RuntimeError(f"existing backup differs from source: {destination}")
        return
    temporary = destination.with_name(f".{destination.name}.tmp-{os.getpid()}")
    if temporary.exists():
        temporary.unlink()
    try:
        shutil.copy2(source, temporary)
        if sha256_file(temporary) != expected_sha256:
            raise RuntimeError(f"backup checksum mismatch: {destination}")
        os.chmod(temporary, 0o444)
        os.replace(temporary, destination)
    finally:
        if temporary.exists():
            temporary.unlink()


def write_new_text(path: Path, text: str) -> None:
    if path.exists():
        raise RuntimeError(f"release metadata already exists: {path}")
    temporary = path.with_name(f".{path.name}.tmp-{os.getpid()}")
    temporary.write_text(text, encoding="utf-8")
    os.chmod(temporary, 0o444)
    os.replace(temporary, path)


def build_release(args: argparse.Namespace) -> dict[str, Any]:
    source_root = args.source_root.resolve()
    summary_path = args.summary.resolve()
    release_root = args.release_root.resolve()
    summary, clip_ids = load_clip_ids(summary_path)

    sources: list[tuple[str, Path, str, int]] = []
    total_bytes = 0
    for clip_id in clip_ids:
        variant_dir = source_root / clip_id / args.variant
        for filename in RUNTIME_FILES:
            source = variant_dir / filename
            if not source.is_file():
                raise RuntimeError(f"missing runtime asset: {source}")
            size = source.stat().st_size
            total_bytes += size
            sources.append((clip_id, source, filename, size))

    if not args.apply:
        return {
            "mode": "dry-run",
            "release_id": args.release_id,
            "clip_count": len(clip_ids),
            "file_count": len(sources),
            "total_bytes": total_bytes,
            "release_root": str(release_root),
        }

    release_root.mkdir(parents=True, exist_ok=True)
    if (release_root / "release_manifest.json").exists():
        raise RuntimeError("release manifest already exists; refusing to replace an established backup")

    source_summary_sha256 = sha256_file(summary_path)
    clip_records: list[dict[str, Any]] = []
    for clip_id in clip_ids:
        source_character_match = SOURCE_CHARACTER_RE.fullmatch(clip_id)
        outputs: dict[str, Any] = {}
        for candidate_clip_id, source, filename, size in sources:
            if candidate_clip_id != clip_id:
                continue
            digest = sha256_file(source)
            destination = release_root / "assets" / clip_id / filename
            copy_verified(source, destination, digest)
            outputs[filename] = {
                "relative_path": destination.relative_to(release_root).as_posix(),
                "bytes": size,
                "sha256": digest,
            }
        packed = source_root / clip_id / args.variant / RUNTIME_FILES[0]
        clip_records.append(
            {
                "clip_id": clip_id,
                "source_character_id": (
                    source_character_match.group(1) if source_character_match else None
                ),
                "variant": args.variant,
                "packed_video": probe_video(packed),
                "outputs": outputs,
            }
        )

    manifest = {
        "format": "corridorkey-cbt-handhold-release-backup.v1",
        "release_id": args.release_id,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "purpose": "Independent NAS recovery copy for the CBT handhold-video release",
        "source": {
            "batch_summary": str(summary_path),
            "batch_summary_sha256": source_summary_sha256,
            "batch_finished_at": summary.get("finished_at"),
            "source_root": str(source_root),
            "variant": args.variant,
        },
        "clip_count": len(clip_records),
        "file_count": len(sources),
        "total_bytes": total_bytes,
        "clips": clip_records,
    }
    write_new_text(
        release_root / "release_manifest.json",
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
    )
    write_new_text(
        release_root / "README.md",
        "\n".join(
            [
                f"# {args.release_id}",
                "",
                "This directory is the independent NAS recovery copy for the CBT handhold release.",
                "Every runtime file is a physical copy verified by SHA-256; no symlinks or hardlinks are used.",
                "Use `release_manifest.json` as the source of truth for recovery and integrity checks.",
                "The separate `cbt_binding_manifest.json` records the published OSS keys and CBT character bindings.",
                "",
            ]
        ),
    )
    return {
        "mode": "apply",
        "release_id": args.release_id,
        "clip_count": len(clip_records),
        "file_count": len(sources),
        "total_bytes": total_bytes,
        "release_root": str(release_root),
        "manifest": str(release_root / "release_manifest.json"),
    }


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--source-root", type=Path, required=True)
    parser.add_argument("--summary", type=Path, required=True)
    parser.add_argument("--release-root", type=Path, required=True)
    parser.add_argument("--release-id", required=True)
    parser.add_argument("--variant", default="corridorkey_adaptive_v1")
    parser.add_argument("--apply", action="store_true")
    return parser.parse_args()


def main() -> int:
    print(json.dumps(build_release(parse_args()), ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
