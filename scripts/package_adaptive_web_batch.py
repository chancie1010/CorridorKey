#!/usr/bin/env python3
"""Batch-package completed CorridorKey clips into runtime-ready web assets."""

from __future__ import annotations

import argparse
import json
import shutil
import sys
import time
import traceback
from datetime import datetime, timezone
from pathlib import Path

try:
    from scripts.package_adaptive_web_assets import package_assets
except ModuleNotFoundError:  # Direct execution adds scripts/, not the repository root, to sys.path.
    from package_adaptive_web_assets import package_assets


EXPECTED_FILES = (
    "main_video_alpha_packed_corridorkey.mp4",
    "main_video_alpha_animation_corridorkey.webp",
    "frame_001_corridorkey.webp",
    "residual_green_score.json",
    "manifest.json",
)
WORKFLOW = "corridorkey_adaptive_web_v1"


def discover_clips(clips_root: Path) -> list[Path]:
    """Return complete CorridorKey clip directories in stable name order."""
    if not clips_root.is_dir():
        raise ValueError(f"Clip root does not exist: {clips_root}")
    clips = []
    for candidate in sorted(clips_root.iterdir()):
        if not candidate.is_dir() or candidate.name.startswith((".", "_")):
            continue
        required = (
            candidate / "Input.mp4",
            candidate / "Output" / "FG",
            candidate / "Output" / "Matte",
        )
        if all(path.exists() for path in required):
            clips.append(candidate)
    return clips


def output_is_complete(output_dir: Path) -> bool:
    """Treat an output as resumable only when every artifact and manifest agree."""
    if not all((output_dir / name).is_file() and (output_dir / name).stat().st_size > 0 for name in EXPECTED_FILES):
        return False
    try:
        manifest = json.loads((output_dir / "manifest.json").read_text(encoding="utf-8"))
        score = json.loads((output_dir / "residual_green_score.json").read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return False
    return (
        manifest.get("workflow") == WORKFLOW
        and score.get("selected_profile") in {"medium", "strong"}
        and manifest.get("outputs", {}).get("packed_mp4") == EXPECTED_FILES[0]
        and manifest.get("outputs", {}).get("transparent_webp") == EXPECTED_FILES[1]
    )


def write_summary(path: Path, summary: dict[str, object]) -> None:
    """Atomically update the operator-visible progress summary."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temporary.replace(path)


def run_batch(
    *,
    clips_root: Path,
    output_root: Path,
    variant: str,
    fps: float,
    webp_fps: float,
    ffmpeg: str,
    resume: bool,
    limit: int | None,
    summary_path: Path,
) -> dict[str, object]:
    clips = discover_clips(clips_root)
    if limit is not None:
        clips = clips[:limit]
    if not clips:
        raise ValueError(f"No complete CorridorKey clips found under {clips_root}")

    started_at = datetime.now(timezone.utc)
    started_clock = time.monotonic()
    completed: list[dict[str, object]] = []
    skipped: list[dict[str, object]] = []
    failures: list[dict[str, object]] = []
    summary: dict[str, object] = {
        "workflow": WORKFLOW,
        "variant": variant,
        "status": "running",
        "started_at": started_at.isoformat(),
        "updated_at": started_at.isoformat(),
        "clips_root": str(clips_root),
        "output_root": str(output_root),
        "total": len(clips),
        "completed": completed,
        "skipped": skipped,
        "failures": failures,
    }
    write_summary(summary_path, summary)

    for index, clip_dir in enumerate(clips, 1):
        clip_started = time.monotonic()
        output_dir = output_root / clip_dir.name / variant
        if resume and output_is_complete(output_dir):
            item = {"clip_id": clip_dir.name, "output_dir": str(output_dir)}
            skipped.append(item)
            print(f"[{index}/{len(clips)}] SKIP {clip_dir.name}", flush=True)
        else:
            print(f"[{index}/{len(clips)}] PACKAGE {clip_dir.name}", flush=True)
            try:
                manifest = package_assets(
                    clip_dir=clip_dir,
                    output_dir=output_dir,
                    source_video=clip_dir / "Input.mp4",
                    fps=fps,
                    webp_fps=webp_fps,
                    ffmpeg=ffmpeg,
                )
                if not output_is_complete(output_dir):
                    raise ValueError("Packager returned without a complete output set")
                item = {
                    "clip_id": clip_dir.name,
                    "output_dir": str(output_dir),
                    "profile": manifest["despill"]["profile"]["name"],
                    "frame_count": manifest["source"]["frame_count"],
                    "elapsed_seconds": round(time.monotonic() - clip_started, 3),
                }
                completed.append(item)
                print(
                    f"[{index}/{len(clips)}] DONE {clip_dir.name} "
                    f"profile={item['profile']} elapsed={item['elapsed_seconds']}s",
                    flush=True,
                )
            except Exception as error:  # Continue the batch and record enough context for retry.
                failure = {
                    "clip_id": clip_dir.name,
                    "output_dir": str(output_dir),
                    "error": f"{type(error).__name__}: {error}",
                    "traceback": traceback.format_exc(),
                    "elapsed_seconds": round(time.monotonic() - clip_started, 3),
                }
                failures.append(failure)
                print(f"[{index}/{len(clips)}] FAILED {clip_dir.name}: {failure['error']}", file=sys.stderr, flush=True)

        summary["updated_at"] = datetime.now(timezone.utc).isoformat()
        summary["completed_count"] = len(completed)
        summary["skipped_count"] = len(skipped)
        summary["failure_count"] = len(failures)
        summary["processed_count"] = len(completed) + len(skipped) + len(failures)
        summary["elapsed_seconds"] = round(time.monotonic() - started_clock, 3)
        write_summary(summary_path, summary)

    summary["status"] = "failed" if failures else "complete"
    summary["finished_at"] = datetime.now(timezone.utc).isoformat()
    summary["elapsed_seconds"] = round(time.monotonic() - started_clock, 3)
    write_summary(summary_path, summary)
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--clips-root", type=Path, required=True)
    parser.add_argument("--output-root", type=Path, required=True)
    parser.add_argument("--variant", default="corridorkey_adaptive_v1")
    parser.add_argument("--fps", type=float, default=24.0)
    parser.add_argument("--webp-fps", type=float, default=18.0)
    parser.add_argument("--ffmpeg", default="ffmpeg")
    parser.add_argument("--resume", action=argparse.BooleanOptionalAction, default=True)
    parser.add_argument("--limit", type=int)
    parser.add_argument("--summary-path", type=Path)
    args = parser.parse_args()

    ffmpeg = shutil.which(args.ffmpeg)
    if not ffmpeg:
        raise SystemExit(f"ffmpeg executable not found: {args.ffmpeg}")
    clips_root = args.clips_root.resolve()
    output_root = args.output_root.resolve()
    summary_path = (
        args.summary_path.resolve()
        if args.summary_path
        else output_root / f"_{args.variant}_batch_summary.json"
    )
    summary = run_batch(
        clips_root=clips_root,
        output_root=output_root,
        variant=args.variant,
        fps=args.fps,
        webp_fps=args.webp_fps,
        ffmpeg=ffmpeg,
        resume=args.resume,
        limit=args.limit,
        summary_path=summary_path,
    )
    print(json.dumps(summary, ensure_ascii=False, indent=2), flush=True)
    if summary["status"] != "complete":
        raise SystemExit(1)


if __name__ == "__main__":
    main()
