import json
from pathlib import Path

from scripts.package_adaptive_web_batch import discover_clips, output_is_complete


EXPECTED = (
    "main_video_alpha_packed_corridorkey.mp4",
    "main_video_alpha_animation_corridorkey.webp",
    "frame_001_corridorkey.webp",
    "residual_green_score.json",
    "manifest.json",
)


def _make_clip(root: Path, name: str, *, complete: bool = True) -> Path:
    clip = root / name
    clip.mkdir()
    if complete:
        (clip / "Input.mp4").touch()
        (clip / "Output" / "FG").mkdir(parents=True)
        (clip / "Output" / "Matte").mkdir(parents=True)
    return clip


def test_discover_clips_filters_incomplete_and_hidden_directories(tmp_path: Path) -> None:
    _make_clip(tmp_path, "clip-b")
    _make_clip(tmp_path, "clip-a")
    _make_clip(tmp_path, "clip-incomplete", complete=False)
    _make_clip(tmp_path, "_operator")

    assert [path.name for path in discover_clips(tmp_path)] == ["clip-a", "clip-b"]


def test_output_is_complete_requires_all_artifacts_and_matching_metadata(tmp_path: Path) -> None:
    for name in EXPECTED:
        (tmp_path / name).write_bytes(b"x")
    (tmp_path / "manifest.json").write_text(
        json.dumps(
            {
                "workflow": "corridorkey_adaptive_web_v1",
                "outputs": {
                    "packed_mp4": EXPECTED[0],
                    "transparent_webp": EXPECTED[1],
                },
            }
        ),
        encoding="utf-8",
    )
    (tmp_path / "residual_green_score.json").write_text(
        json.dumps({"selected_profile": "medium"}),
        encoding="utf-8",
    )

    assert output_is_complete(tmp_path)
    (tmp_path / EXPECTED[0]).unlink()
    assert not output_is_complete(tmp_path)
