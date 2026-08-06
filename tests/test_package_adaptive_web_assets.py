import pytest

from scripts.package_adaptive_web_assets import converted_frame_count, sample_indices, select_profile


def test_medium_is_the_default_profile() -> None:
    assert (
        select_profile(
            weighted_mean_255=0.8,
            p95_255=3.0,
            fraction_over_8_255=0.01,
        )
        == "medium"
    )


def test_strong_requires_material_area_and_intensity() -> None:
    assert (
        select_profile(
            weighted_mean_255=3.0,
            p95_255=10.0,
            fraction_over_8_255=0.08,
        )
        == "strong"
    )
    assert (
        select_profile(
            weighted_mean_255=3.0,
            p95_255=12.0,
            fraction_over_8_255=0.01,
        )
        == "medium"
    )


def test_strong_also_triggers_on_high_weighted_mean() -> None:
    assert (
        select_profile(
            weighted_mean_255=4.0,
            p95_255=2.0,
            fraction_over_8_255=0.0,
        )
        == "strong"
    )


def test_sampling_includes_first_and_last_frame() -> None:
    sampled = sample_indices(121, 24)
    assert sampled[0] == 0
    assert sampled[-1] == 120
    assert len(sampled) == 24


def test_converted_frame_count_matches_ffmpeg_flooring() -> None:
    assert converted_frame_count(121, 24.0, 18.0) == 90


@pytest.mark.parametrize("frame_count,source_fps,target_fps", [(0, 24.0, 18.0), (1, 0.0, 18.0)])
def test_converted_frame_count_rejects_invalid_inputs(
    frame_count: int,
    source_fps: float,
    target_fps: float,
) -> None:
    with pytest.raises(ValueError):
        converted_frame_count(frame_count, source_fps, target_fps)
