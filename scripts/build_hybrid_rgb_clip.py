#!/usr/bin/env python3
"""Build a detail-preserving hybrid foreground sequence.

CorridorKey reconstructs straight foreground RGB for the whole subject.  That
is valuable around hair, motion blur, and translucent edges, but it can soften
opaque facial and clothing detail.  This tool keeps CorridorKey RGB near the
matte boundary and restores source-video RGB only in a safely eroded opaque
core.  The resulting clip can be passed directly to
``package_adaptive_web_assets.py`` and keeps the same straight RGB + Alpha
runtime contract.
"""

from __future__ import annotations

import argparse
import json
import os
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path

os.environ.setdefault("OPENCV_IO_ENABLE_OPENEXR", "1")

import cv2  # noqa: E402 - OpenEXR must be enabled before importing OpenCV.
import numpy as np  # noqa: E402


EXR_WRITE_FLAGS = [
    cv2.IMWRITE_EXR_TYPE,
    cv2.IMWRITE_EXR_TYPE_HALF,
    cv2.IMWRITE_EXR_COMPRESSION,
    cv2.IMWRITE_EXR_COMPRESSION_PXR24,
]


@dataclass(frozen=True)
class HybridSettings:
    alpha_start: float = 0.90
    alpha_full: float = 0.995
    core_start_px: float = 4.0
    core_full_px: float = 12.0
    source_despill_strength: float = 0.85
    source_despill_tolerance_255: float = 3.0


def smoothstep(low: float, high: float, value: np.ndarray) -> np.ndarray:
    """Return a smooth 0..1 transition without hard blend seams."""
    if high <= low:
        raise ValueError(f"smoothstep high must exceed low: {low}, {high}")
    unit = np.clip((value - low) / (high - low), 0.0, 1.0)
    return unit * unit * (3.0 - 2.0 * unit)


def source_core_weight(alpha: np.ndarray, settings: HybridSettings) -> np.ndarray:
    """Compute the source-RGB weight, keeping CorridorKey at every boundary."""
    alpha = np.clip(alpha.astype(np.float32), 0.0, 1.0)
    opaque_region = (alpha >= settings.alpha_start).astype(np.uint8)
    distance = cv2.distanceTransform(opaque_region, cv2.DIST_L2, 5)
    alpha_confidence = smoothstep(settings.alpha_start, settings.alpha_full, alpha)
    edge_clearance = smoothstep(settings.core_start_px, settings.core_full_px, distance)
    return np.clip(alpha_confidence * edge_clearance, 0.0, 1.0)


def despill_source_bgr(source_bgr: np.ndarray, settings: HybridSettings) -> np.ndarray:
    """Remove green excess from source RGB without filtering spatial detail."""
    result = source_bgr.astype(np.float32).copy()
    blue = result[..., 0]
    green = result[..., 1]
    red = result[..., 2]
    neutral = (red + blue) * 0.5
    tolerance = settings.source_despill_tolerance_255 / 255.0
    excess = np.maximum(green - neutral - tolerance, 0.0)
    result[..., 1] = green - settings.source_despill_strength * excess
    return np.clip(result, 0.0, 1.0)


def blend_hybrid_bgr(
    source_bgr: np.ndarray,
    corridorkey_bgr: np.ndarray,
    alpha: np.ndarray,
    settings: HybridSettings,
) -> tuple[np.ndarray, np.ndarray]:
    """Blend source detail into the opaque core and return RGB plus weight."""
    if source_bgr.shape != corridorkey_bgr.shape:
        raise ValueError(f"RGB shape mismatch: source={source_bgr.shape}, CorridorKey={corridorkey_bgr.shape}")
    if alpha.shape != source_bgr.shape[:2]:
        raise ValueError(f"Alpha shape mismatch: alpha={alpha.shape}, RGB={source_bgr.shape[:2]}")

    weight = source_core_weight(alpha, settings)
    source_clean = despill_source_bgr(source_bgr, settings)
    hybrid = corridorkey_bgr * (1.0 - weight[..., None]) + source_clean * weight[..., None]
    return np.clip(hybrid, 0.0, 1.0).astype(np.float32), weight


def _read_exr(path: Path) -> np.ndarray:
    image = cv2.imread(str(path), cv2.IMREAD_UNCHANGED)
    if image is None:
        raise ValueError(f"Failed to read EXR: {path}")
    return image.astype(np.float32)


def build_hybrid_clip(
    *,
    source_video: Path,
    corridorkey_fg_dir: Path,
    matte_dir: Path,
    output_clip_dir: Path,
    settings: HybridSettings,
    overwrite: bool = False,
) -> dict[str, object]:
    foregrounds = sorted(corridorkey_fg_dir.glob("*.exr"))
    mattes = sorted(matte_dir.glob("*.exr"))
    if not foregrounds or len(foregrounds) != len(mattes):
        raise ValueError(f"FG/Matte mismatch: foreground={len(foregrounds)}, matte={len(mattes)}")

    output_root = output_clip_dir / "Output"
    output_fg_dir = output_root / "FG"
    output_matte_dir = output_root / "Matte"
    output_fg_dir.mkdir(parents=True, exist_ok=True)
    output_matte_dir.mkdir(parents=True, exist_ok=True)

    if not overwrite and any(output_fg_dir.glob("*.exr")):
        raise FileExistsError(f"Hybrid FG output already exists: {output_fg_dir}")

    capture = cv2.VideoCapture(str(source_video))
    if not capture.isOpened():
        raise ValueError(f"Failed to open source video: {source_video}")

    weight_sum = 0.0
    weight_pixels = 0
    frame_count = 0
    try:
        for index, (foreground_path, matte_path) in enumerate(zip(foregrounds, mattes, strict=True)):
            ok, source_frame = capture.read()
            if not ok:
                raise ValueError(f"Source video ended before frame {index}")

            source = source_frame.astype(np.float32) / 255.0
            foreground = _read_exr(foreground_path)
            if foreground.ndim != 3 or foreground.shape[2] < 3:
                raise ValueError(f"Unexpected foreground shape in {foreground_path}: {foreground.shape}")
            foreground = foreground[..., :3]

            matte = _read_exr(matte_path)
            if matte.ndim == 3:
                matte = matte[..., 0]

            hybrid, weight = blend_hybrid_bgr(source, foreground, matte, settings)
            output_fg = output_fg_dir / foreground_path.name
            if not cv2.imwrite(str(output_fg), hybrid, EXR_WRITE_FLAGS):
                raise ValueError(f"Failed to write hybrid foreground: {output_fg}")

            output_matte = output_matte_dir / matte_path.name
            if output_matte.exists() or output_matte.is_symlink():
                output_matte.unlink()
            output_matte.symlink_to(matte_path.resolve())

            weight_sum += float(weight.sum())
            weight_pixels += int(weight.size)
            frame_count += 1
    finally:
        capture.release()

    manifest = {
        "workflow": "corridorkey_hybrid_rgb_v1",
        "created_at": datetime.now(timezone.utc).isoformat(),
        "source_video": str(source_video.resolve()),
        "corridorkey_fg_dir": str(corridorkey_fg_dir.resolve()),
        "matte_dir": str(matte_dir.resolve()),
        "output_clip_dir": str(output_clip_dir.resolve()),
        "frame_count": frame_count,
        "settings": asdict(settings),
        "mean_source_rgb_weight": weight_sum / weight_pixels if weight_pixels else 0.0,
        "runtime_contract": "straight RGB left + Alpha right; unchanged from current CBT shader",
    }
    manifest_path = output_clip_dir / "hybrid_manifest.json"
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-video", type=Path, required=True)
    parser.add_argument("--corridorkey-fg-dir", type=Path, required=True)
    parser.add_argument("--matte-dir", type=Path, required=True)
    parser.add_argument("--output-clip-dir", type=Path, required=True)
    parser.add_argument("--alpha-start", type=float, default=HybridSettings.alpha_start)
    parser.add_argument("--alpha-full", type=float, default=HybridSettings.alpha_full)
    parser.add_argument("--core-start-px", type=float, default=HybridSettings.core_start_px)
    parser.add_argument("--core-full-px", type=float, default=HybridSettings.core_full_px)
    parser.add_argument("--source-despill-strength", type=float, default=HybridSettings.source_despill_strength)
    parser.add_argument(
        "--source-despill-tolerance-255",
        type=float,
        default=HybridSettings.source_despill_tolerance_255,
    )
    parser.add_argument("--overwrite", action="store_true")
    args = parser.parse_args()

    settings = HybridSettings(
        alpha_start=args.alpha_start,
        alpha_full=args.alpha_full,
        core_start_px=args.core_start_px,
        core_full_px=args.core_full_px,
        source_despill_strength=args.source_despill_strength,
        source_despill_tolerance_255=args.source_despill_tolerance_255,
    )
    manifest = build_hybrid_clip(
        source_video=args.source_video,
        corridorkey_fg_dir=args.corridorkey_fg_dir,
        matte_dir=args.matte_dir,
        output_clip_dir=args.output_clip_dir,
        settings=settings,
        overwrite=args.overwrite,
    )
    print(json.dumps(manifest, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
