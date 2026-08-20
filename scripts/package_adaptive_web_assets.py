#!/usr/bin/env python3
"""Package CorridorKey EXR outputs for runtime playback with adaptive despill.

The script scores the edge pixels after the default medium despill pass. It
keeps that profile for normal material and escalates to the strong profile only
when the affected area and residual intensity cross the documented thresholds.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path

os.environ.setdefault("OPENCV_IO_ENABLE_OPENEXR", "1")

import cv2  # noqa: E402 - OpenEXR support must be enabled before importing OpenCV.
import numpy as np  # noqa: E402


@dataclass(frozen=True)
class DespillProfile:
    name: str
    edge_iterations: int
    edge_gain: float
    strength: float
    tolerance_255: float


MEDIUM = DespillProfile("medium", edge_iterations=5, edge_gain=5.0, strength=0.90, tolerance_255=1.0)
STRONG = DespillProfile("strong", edge_iterations=7, edge_gain=6.0, strength=1.00, tolerance_255=0.0)


def select_profile(*, weighted_mean_255: float, p95_255: float, fraction_over_8_255: float) -> str:
    """Return the production profile selected by the residual-green rule."""
    strong = (fraction_over_8_255 >= 0.08 and p95_255 >= 10.0) or weighted_mean_255 >= 4.0
    return "strong" if strong else "medium"


def sample_indices(count: int, wanted: int) -> list[int]:
    if count <= 0:
        return []
    if count <= wanted:
        return list(range(count))
    return sorted(set(np.linspace(0, count - 1, wanted).round().astype(int).tolist()))


def converted_frame_count(frame_count: int, source_fps: float, target_fps: float) -> int:
    """Match FFmpeg's default floor behavior when reducing a complete sequence."""
    if frame_count <= 0 or source_fps <= 0 or target_fps <= 0:
        raise ValueError("Frame count and frame rates must be positive")
    return max(1, int(frame_count * target_fps / source_fps))


def _unit_float(image: np.ndarray) -> np.ndarray:
    if np.issubdtype(image.dtype, np.integer):
        return image.astype(np.float32) / np.iinfo(image.dtype).max
    result = image.astype(np.float32)
    if float(np.nanmax(result)) > 1.5:
        result /= 255.0
    return np.clip(result, 0.0, 1.0)


def score_residual_green(fg_dir: Path, matte_dir: Path, sample_count: int = 24) -> dict[str, object]:
    foregrounds = sorted(fg_dir.glob("*.exr"))
    mattes = sorted(matte_dir.glob("*.exr"))
    frame_count = min(len(foregrounds), len(mattes))
    if frame_count == 0 or len(foregrounds) != len(mattes):
        raise ValueError(
            f"FG/Matte sequence mismatch: foreground={len(foregrounds)}, matte={len(mattes)}"
        )

    residual_values: list[np.ndarray] = []
    edge_weights: list[np.ndarray] = []
    sampled = sample_indices(frame_count, sample_count)
    kernel = np.ones((3, 3), np.uint8)

    for index in sampled:
        foreground = cv2.imread(str(foregrounds[index]), cv2.IMREAD_UNCHANGED)
        matte = cv2.imread(str(mattes[index]), cv2.IMREAD_UNCHANGED)
        if foreground is None or matte is None:
            raise ValueError(f"Failed to read EXR frame {index}")

        foreground = _unit_float(foreground)
        matte = _unit_float(matte)
        if matte.ndim == 3:
            matte = matte[..., 0]

        blue, green, red = cv2.split(foreground[..., :3])
        dilated = cv2.dilate(matte, kernel, iterations=MEDIUM.edge_iterations)
        eroded = cv2.erode(matte, kernel, iterations=MEDIUM.edge_iterations)
        edge = np.clip((dilated - eroded) * MEDIUM.edge_gain, 0.0, 1.0)
        valid = (edge > 0.05) & (matte > 0.01)
        if not np.any(valid):
            continue

        neutral = (red + blue) * 0.5
        excess = np.maximum(green - neutral - (MEDIUM.tolerance_255 / 255.0), 0.0)
        green_after_medium = green - MEDIUM.strength * excess * edge
        residual = np.maximum(green_after_medium - neutral, 0.0)
        residual_values.append(residual[valid])
        edge_weights.append(edge[valid])

    if not residual_values:
        raise ValueError("No valid edge pixels found in the sampled frames")

    residual = np.concatenate(residual_values)
    weights = np.concatenate(edge_weights)
    weighted_mean_255 = float(np.average(residual, weights=weights) * 255.0)
    p95_255 = float(np.quantile(residual, 0.95) * 255.0)
    fraction_over_3_255 = float(np.mean(residual > (3.0 / 255.0)))
    fraction_over_8_255 = float(np.mean(residual > (8.0 / 255.0)))
    selected = select_profile(
        weighted_mean_255=weighted_mean_255,
        p95_255=p95_255,
        fraction_over_8_255=fraction_over_8_255,
    )

    return {
        "frame_count": frame_count,
        "sampled_frames": sampled,
        "edge_pixel_count": int(residual.size),
        "weighted_mean_255": round(weighted_mean_255, 4),
        "p95_255": round(p95_255, 4),
        "fraction_over_3_255": round(fraction_over_3_255, 6),
        "fraction_over_8_255": round(fraction_over_8_255, 6),
        "selected_profile": selected,
    }


def _repeat_filter(name: str, count: int) -> str:
    return ",".join([name] * count)


def _base_filter(profile: DespillProfile, *, matte_outputs: int) -> str:
    matte_labels = ["md", "me", "ma", "avis"][:matte_outputs]
    split = f"[1:v]format=gray,split={matte_outputs}" + "".join(f"[{name}]" for name in matte_labels)
    dilation = _repeat_filter("dilation", profile.edge_iterations)
    erosion = _repeat_filter("erosion", profile.edge_iterations)
    tolerance = profile.tolerance_255
    return ";".join(
        [
            "[0:v]format=gbrp,split=2[fgo][fgi]",
            split,
            f"[md]{dilation}[di]",
            f"[me]{erosion}[er]",
            f"[di][er]blend=all_mode=subtract,lut=y='min(255,val*{profile.edge_gain:g})'[edge]",
            (
                "[fgi]geq="
                "r='r(X,Y)':"
                f"g='g(X,Y)-{profile.strength:.2f}*max(0,g(X,Y)-(r(X,Y)+b(X,Y))/2-{tolerance:g})':"
                "b='b(X,Y)'[clean]"
            ),
            "[fgo][clean][edge]maskedmerge[despill]",
        ]
    )


def _run(command: list[str]) -> None:
    subprocess.run(command, check=True)


def package_assets(
    *,
    clip_dir: Path,
    output_dir: Path,
    source_video: Path | None,
    fps: float,
    webp_fps: float,
    ffmpeg: str,
    packed_alpha_mode: str = "premultiplied",
    packed_crf: int = 15,
) -> dict[str, object]:
    if packed_alpha_mode not in {"premultiplied", "straight"}:
        raise ValueError(f"Unsupported packed alpha mode: {packed_alpha_mode}")
    if not 0 <= packed_crf <= 51:
        raise ValueError(f"Packed CRF must be between 0 and 51: {packed_crf}")

    fg_dir = clip_dir / "Output" / "FG"
    matte_dir = clip_dir / "Output" / "Matte"
    score = score_residual_green(fg_dir, matte_dir)
    profile = STRONG if score["selected_profile"] == "strong" else MEDIUM
    frame_count = int(score["frame_count"])

    first_fg = sorted(fg_dir.glob("*.exr"))[0]
    first_matte = sorted(matte_dir.glob("*.exr"))[0]
    image = cv2.imread(str(first_fg), cv2.IMREAD_UNCHANGED)
    if image is None:
        raise ValueError(f"Failed to read {first_fg}")
    height, width = image.shape[:2]
    start_number = int(first_fg.stem)

    output_dir.mkdir(parents=True, exist_ok=True)
    packed = output_dir / "main_video_alpha_packed_corridorkey.mp4"
    animation = output_dir / "main_video_alpha_animation_corridorkey.webp"
    preview = output_dir / "frame_001_corridorkey.webp"
    score_path = output_dir / "residual_green_score.json"
    manifest_path = output_dir / "manifest.json"

    common_inputs = [
        ffmpeg,
        "-y",
        "-hide_banner",
        "-loglevel",
        "error",
        "-framerate",
        str(fps),
        "-start_number",
        str(start_number),
        "-i",
        str(fg_dir / "%05d.exr"),
        "-framerate",
        str(fps),
        "-start_number",
        str(start_number),
        "-i",
        str(matte_dir / "%05d.exr"),
    ]

    if packed_alpha_mode == "straight":
        packed_rgb_filters = [
            "[despill]format=gbrp[left]",
            "[ma]nullsink",
        ]
    else:
        packed_rgb_filters = [
            f"color=c=black:s={width}x{height}:r={fps}[black]",
            "[black]format=gbrp[black3]",
            "[ma]format=gbrp[mask3]",
            "[black3][despill][mask3]maskedmerge[left]",
        ]
    packed_filter = ";".join(
        [
            _base_filter(profile, matte_outputs=4),
            *packed_rgb_filters,
            "[avis]format=gbrp[alpha3]",
            "[left][alpha3]hstack=inputs=2,format=yuv420p[out]",
        ]
    )
    _run(
        common_inputs
        + [
            "-filter_complex",
            packed_filter,
            "-map",
            "[out]",
            "-frames:v",
            str(frame_count),
            "-c:v",
            "libx264",
            "-preset",
            "medium",
            "-crf",
            str(packed_crf),
            "-movflags",
            "+faststart",
            str(packed),
        ]
    )

    rgba_filter = ";".join(
        [
            _base_filter(profile, matte_outputs=3),
            f"[despill][ma]alphamerge,format=yuva420p,fps={webp_fps}[out]",
        ]
    )
    webp_frames = converted_frame_count(frame_count, fps, webp_fps)
    _run(
        common_inputs
        + [
            "-filter_complex",
            rgba_filter,
            "-map",
            "[out]",
            "-frames:v",
            str(webp_frames),
            "-c:v",
            "libwebp_anim",
            "-quality",
            "75",
            "-loop",
            "0",
            str(animation),
        ]
    )

    preview_filter = ";".join(
        [
            _base_filter(profile, matte_outputs=3),
            "[despill][ma]alphamerge,format=yuva420p[out]",
        ]
    )
    _run(
        [
            ffmpeg,
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            "-i",
            str(first_fg),
            "-i",
            str(first_matte),
            "-filter_complex",
            preview_filter,
            "-map",
            "[out]",
            "-frames:v",
            "1",
            "-c:v",
            "libwebp",
            "-quality",
            "90",
            str(preview),
        ]
    )

    score_path.write_text(json.dumps(score, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    manifest = {
        "workflow": "corridorkey_adaptive_web_v1",
        "created_at": datetime.now(timezone.utc).isoformat(),
        "source_video": str(source_video) if source_video else None,
        "clip_dir": str(clip_dir),
        "source": {"width": width, "height": height, "fps": fps, "frame_count": frame_count},
        "despill": {"score": score, "profile": asdict(profile)},
        "outputs": {
            "packed_mp4": packed.name,
            "packed_alpha_mode": packed_alpha_mode,
            "packed_crf": packed_crf,
            "transparent_webp": animation.name,
            "preview_webp": preview.name,
            "webp_fps": webp_fps,
            "webp_frames": webp_frames,
        },
    }
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--clip-dir", type=Path, required=True, help="CorridorKey clip directory")
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--source-video", type=Path)
    parser.add_argument("--fps", type=float, default=24.0)
    parser.add_argument("--webp-fps", type=float, default=18.0)
    parser.add_argument("--ffmpeg", default="ffmpeg")
    parser.add_argument(
        "--packed-alpha-mode",
        choices=("premultiplied", "straight"),
        default="premultiplied",
        help="RGB contract for the left half; the current native shader expects straight RGB",
    )
    parser.add_argument("--packed-crf", type=int, default=15)
    args = parser.parse_args()

    ffmpeg = shutil.which(args.ffmpeg)
    if not ffmpeg:
        raise SystemExit(f"ffmpeg executable not found: {args.ffmpeg}")

    manifest = package_assets(
        clip_dir=args.clip_dir.resolve(),
        output_dir=args.output_dir.resolve(),
        source_video=args.source_video.resolve() if args.source_video else None,
        fps=args.fps,
        webp_fps=args.webp_fps,
        ffmpeg=ffmpeg,
        packed_alpha_mode=args.packed_alpha_mode,
        packed_crf=args.packed_crf,
    )
    print(json.dumps(manifest, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
