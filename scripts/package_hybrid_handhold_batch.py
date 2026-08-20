#!/usr/bin/env python3
"""Build detail-preserving Hybrid RGB assets for a formal handhold inventory.

The formal CBT audit is the source of truth.  For every listed clip this job
restores source-video RGB only in the safely opaque core, keeps CorridorKey RGB
at the boundary, retains the original CorridorKey matte, and packages the
result as straight-RGB + Alpha packed MP4 at CRF 10.

Hybrid EXRs are temporary compute data.  Runtime assets and resumable progress
are written to the NAS output root supplied by the operator.
"""

from __future__ import annotations

import argparse
import json
import shutil
import time
import traceback
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import cv2

try:
    from scripts.build_hybrid_rgb_clip import HybridSettings, build_hybrid_clip
    from scripts.package_adaptive_web_assets import package_assets
except ModuleNotFoundError:  # Direct execution adds scripts/, not the repository root.
    from build_hybrid_rgb_clip import HybridSettings, build_hybrid_clip
    from package_adaptive_web_assets import package_assets


VARIANT = "corridorkey_hybrid_rgb_v1"
EXPECTED_FILES = (
    "main_video_alpha_packed_corridorkey.mp4",
    "main_video_alpha_animation_corridorkey.webp",
    "frame_001_corridorkey.webp",
    "residual_green_score.json",
    "manifest.json",
    "hybrid_manifest.json",
)


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def write_json_atomic(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.tmp")
    temporary.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temporary.replace(path)


def locate_clip(clip_id: str, roots: list[Path]) -> Path:
    names = (clip_id, f"{clip_id}_clarity_ab")
    matches: list[Path] = []
    for root in roots:
        for name in names:
            candidate = root / name
            required = (
                candidate / "Input.mp4",
                candidate / "Output" / "FG",
                candidate / "Output" / "Matte",
            )
            if all(path.exists() for path in required):
                matches.append(candidate)
    if not matches:
        raise FileNotFoundError(f"No complete CorridorKey clip found for {clip_id}")
    exact = [path for path in matches if path.name == clip_id]
    return exact[0] if exact else matches[0]


def output_is_complete(output_dir: Path) -> bool:
    if not all((output_dir / name).is_file() and (output_dir / name).stat().st_size > 0 for name in EXPECTED_FILES):
        return False
    try:
        package_manifest = json.loads((output_dir / "manifest.json").read_text(encoding="utf-8"))
        hybrid_manifest = json.loads((output_dir / "hybrid_manifest.json").read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return False
    outputs = package_manifest.get("outputs") or {}
    return (
        hybrid_manifest.get("workflow") == VARIANT
        and outputs.get("packed_alpha_mode") == "straight"
        and outputs.get("packed_crf") == 10
        and outputs.get("packed_mp4") == EXPECTED_FILES[0]
    )


def video_fps(path: Path) -> float:
    capture = cv2.VideoCapture(str(path))
    if not capture.isOpened():
        raise ValueError(f"failed to open source video for FPS detection: {path}")
    try:
        fps = float(capture.get(cv2.CAP_PROP_FPS))
    finally:
        capture.release()
    if fps <= 0:
        raise ValueError(f"invalid source FPS for {path}: {fps}")
    return fps


def build_one(
    *,
    clip_id: str,
    raw_clip: Path,
    output_root: Path,
    intermediate_root: Path,
    ffmpeg: str,
    fps_override: float | None,
) -> dict[str, Any]:
    started = time.monotonic()
    final_dir = output_root / clip_id / VARIANT
    if output_is_complete(final_dir):
        return {
            "clip_id": clip_id,
            "status": "skipped_complete",
            "raw_clip": str(raw_clip),
            "output_dir": str(final_dir),
            "elapsed_seconds": round(time.monotonic() - started, 3),
        }

    work_dir = intermediate_root / clip_id
    if work_dir.exists():
        shutil.rmtree(work_dir)
    work_dir.mkdir(parents=True)

    staging = final_dir.with_name(f".{VARIANT}.staging")
    if staging.exists():
        shutil.rmtree(staging)
    staging.mkdir(parents=True)

    try:
        source_fps = fps_override or video_fps(raw_clip / "Input.mp4")
        hybrid = build_hybrid_clip(
            source_video=raw_clip / "Input.mp4",
            corridorkey_fg_dir=raw_clip / "Output" / "FG",
            matte_dir=raw_clip / "Output" / "Matte",
            output_clip_dir=work_dir,
            settings=HybridSettings(),
        )
        packaged = package_assets(
            clip_dir=work_dir,
            output_dir=staging,
            source_video=raw_clip / "Input.mp4",
            fps=source_fps,
            webp_fps=18.0,
            ffmpeg=ffmpeg,
            packed_alpha_mode="straight",
            packed_crf=10,
        )
        shutil.copy2(work_dir / "hybrid_manifest.json", staging / "hybrid_manifest.json")
        if not output_is_complete(staging):
            raise RuntimeError("staged Hybrid RGB output failed completeness validation")

        if final_dir.exists():
            archive = final_dir.with_name(f"{VARIANT}_superseded_{datetime.now().strftime('%Y%m%d%H%M%S')}")
            final_dir.rename(archive)
        staging.rename(final_dir)
        shutil.rmtree(work_dir)
        return {
            "clip_id": clip_id,
            "status": "completed",
            "raw_clip": str(raw_clip),
            "output_dir": str(final_dir),
            "frame_count": hybrid["frame_count"],
            "source_fps": source_fps,
            "mean_source_rgb_weight": hybrid["mean_source_rgb_weight"],
            "despill_profile": packaged["despill"]["profile"]["name"],
            "elapsed_seconds": round(time.monotonic() - started, 3),
        }
    except Exception:
        if staging.exists():
            shutil.rmtree(staging)
        raise


def run(args: argparse.Namespace) -> dict[str, Any]:
    audit = json.loads(args.audit.read_text(encoding="utf-8"))
    items = list(audit.get("items") or [])
    if len(items) != int(audit.get("expected_formal_assets") or 0):
        raise RuntimeError("formal audit item count is inconsistent")
    all_clip_ids = [str(item["clip_id"]) for item in items]
    if len(all_clip_ids) != len(set(all_clip_ids)):
        raise RuntimeError("formal audit contains duplicate clip ids")
    if args.shard_count <= 0 or not 0 <= args.shard_index < args.shard_count:
        raise RuntimeError("shard index must be within the configured shard count")
    clip_ids = all_clip_ids[args.shard_index :: args.shard_count]
    if not clip_ids:
        raise RuntimeError("selected shard contains no clips")

    raw_roots = [path.resolve() for path in args.raw_root]
    located = {clip_id: locate_clip(clip_id, raw_roots) for clip_id in clip_ids}
    summary: dict[str, Any] = {
        "format": "corridorkey-hybrid-handhold-batch.v1",
        "workflow": VARIANT,
        "status": "running",
        "started_at": utc_now(),
        "updated_at": utc_now(),
        "audit": str(args.audit.resolve()),
        "inventory_total": len(all_clip_ids),
        "shard_index": args.shard_index,
        "shard_count": args.shard_count,
        "total": len(clip_ids),
        "completed": [],
        "failures": [],
    }
    write_json_atomic(args.summary, summary)

    for index, clip_id in enumerate(clip_ids, 1):
        print(f"[{index}/{len(clip_ids)}] HYBRID {clip_id}", flush=True)
        try:
            result = build_one(
                clip_id=clip_id,
                raw_clip=located[clip_id],
                output_root=args.output_root,
                intermediate_root=args.intermediate_root,
                ffmpeg=args.ffmpeg,
                fps_override=args.fps,
            )
            summary["completed"].append(result)
            print(f"[{index}/{len(clip_ids)}] {result['status']} {clip_id}", flush=True)
        except Exception as error:  # Continue so the summary contains the whole failure set.
            failure = {
                "clip_id": clip_id,
                "status": "failed",
                "error": f"{type(error).__name__}: {error}",
                "traceback": traceback.format_exc(),
            }
            summary["failures"].append(failure)
            print(f"[{index}/{len(clip_ids)}] FAILED {clip_id}: {failure['error']}", flush=True)
        summary["updated_at"] = utc_now()
        summary["processed_count"] = len(summary["completed"]) + len(summary["failures"])
        summary["failure_count"] = len(summary["failures"])
        write_json_atomic(args.summary, summary)

    summary["status"] = "failed" if summary["failures"] else "complete"
    summary["finished_at"] = utc_now()
    write_json_atomic(args.summary, summary)
    return summary


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--audit", type=Path, required=True)
    parser.add_argument("--raw-root", type=Path, action="append", required=True)
    parser.add_argument("--output-root", type=Path, required=True)
    parser.add_argument("--intermediate-root", type=Path, required=True)
    parser.add_argument("--summary", type=Path, required=True)
    parser.add_argument("--ffmpeg", default="ffmpeg")
    parser.add_argument(
        "--fps",
        type=float,
        help="Optional batch-wide FPS override; default reads each source video",
    )
    parser.add_argument("--shard-count", type=int, default=1)
    parser.add_argument("--shard-index", type=int, default=0)
    return parser.parse_args()


def main() -> int:
    result = run(parse_args())
    print(json.dumps(result, ensure_ascii=False, indent=2), flush=True)
    return 1 if result["status"] != "complete" else 0


if __name__ == "__main__":
    raise SystemExit(main())
