#!/usr/bin/env python3
"""Verify Hybrid RGB outputs against the currently published handhold assets."""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


EXPECTED_FILES = (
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


def probe(path: Path, ffprobe: str) -> dict[str, Any]:
    completed = subprocess.run(
        [
            ffprobe,
            "-v",
            "error",
            "-select_streams",
            "v:0",
            "-show_entries",
            "stream=codec_name,width,height,pix_fmt,r_frame_rate,nb_frames:format=duration",
            "-of",
            "json",
            str(path),
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    payload = json.loads(completed.stdout)
    stream = payload["streams"][0]
    return {
        "codec_name": stream.get("codec_name"),
        "width": int(stream["width"]),
        "height": int(stream["height"]),
        "pix_fmt": stream.get("pix_fmt"),
        "r_frame_rate": stream.get("r_frame_rate"),
        "nb_frames": int(stream["nb_frames"]),
        "duration": float(payload["format"]["duration"]),
    }


def previous_assets(release_roots: list[Path]) -> dict[str, Path]:
    result: dict[str, Path] = {}
    for root in release_roots:
        manifest = json.loads((root / "cbt_binding_manifest.json").read_text(encoding="utf-8"))
        for item in manifest.get("items") or []:
            result[str(item["clip_id"])] = Path(item["asset_path"])
    return result


def verify(args: argparse.Namespace) -> dict[str, Any]:
    audit = json.loads(args.audit.read_text(encoding="utf-8"))
    items = list(audit.get("items") or [])
    old_assets = previous_assets(args.previous_release_root)
    results: list[dict[str, Any]] = []
    errors: list[dict[str, str]] = []

    for item in items:
        clip_id = str(item["clip_id"])
        output_dir = args.output_root / clip_id / args.variant
        try:
            missing = [name for name in EXPECTED_FILES if not (output_dir / name).is_file()]
            if missing:
                raise RuntimeError(f"missing files: {missing}")
            manifest = json.loads((output_dir / "manifest.json").read_text(encoding="utf-8"))
            hybrid = json.loads((output_dir / "hybrid_manifest.json").read_text(encoding="utf-8"))
            outputs = manifest.get("outputs") or {}
            if outputs.get("packed_alpha_mode") != "straight" or outputs.get("packed_crf") != 10:
                raise RuntimeError("packed output is not straight RGB at CRF 10")
            if hybrid.get("workflow") != args.variant:
                raise RuntimeError("unexpected Hybrid RGB workflow")

            new_path = output_dir / EXPECTED_FILES[0]
            old_path = old_assets.get(clip_id)
            if old_path is None or not old_path.is_file():
                raise RuntimeError("previous published asset is unavailable")
            new_probe = probe(new_path, args.ffprobe)
            old_probe = probe(old_path, args.ffprobe)
            comparable = ("width", "height", "r_frame_rate", "nb_frames")
            drift = {key: (old_probe[key], new_probe[key]) for key in comparable if old_probe[key] != new_probe[key]}
            if abs(old_probe["duration"] - new_probe["duration"]) > 0.002:
                drift["duration"] = (old_probe["duration"], new_probe["duration"])
            if drift:
                raise RuntimeError(f"runtime media contract drift: {drift}")
            if new_probe["codec_name"] != "h264" or new_probe["pix_fmt"] != "yuv420p":
                raise RuntimeError(f"unsupported packed media format: {new_probe}")

            results.append(
                {
                    "clip_id": clip_id,
                    "character_id": item["character_id"],
                    "character_name": item.get("character_name"),
                    "packed_path": str(new_path),
                    "packed_bytes": new_path.stat().st_size,
                    "packed_sha256": sha256_file(new_path),
                    "media": new_probe,
                    "despill_profile": manifest["despill"]["profile"]["name"],
                }
            )
        except Exception as error:  # Keep a complete audit instead of stopping at the first item.
            errors.append({"clip_id": clip_id, "error": f"{type(error).__name__}: {error}"})

    payload = {
        "format": "corridorkey-hybrid-handhold-verification.v1",
        "verified_at": datetime.now(timezone.utc).isoformat(),
        "variant": args.variant,
        "expected": len(items),
        "verified": len(results),
        "failed": len(errors),
        "status": "complete" if not errors and len(results) == len(items) else "failed",
        "errors": errors,
        "items": results,
    }
    temporary = args.summary.with_name(f".{args.summary.name}.tmp")
    temporary.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temporary.replace(args.summary)
    return payload


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--audit", type=Path, required=True)
    parser.add_argument("--output-root", type=Path, required=True)
    parser.add_argument("--variant", default="corridorkey_hybrid_rgb_v1")
    parser.add_argument("--previous-release-root", type=Path, action="append", required=True)
    parser.add_argument("--summary", type=Path, required=True)
    parser.add_argument("--ffprobe", default="ffprobe")
    return parser.parse_args()


def main() -> int:
    result = verify(parse_args())
    print(json.dumps({key: result[key] for key in ("status", "expected", "verified", "failed")}, indent=2))
    return 0 if result["status"] == "complete" else 1


if __name__ == "__main__":
    raise SystemExit(main())
