import numpy as np

from scripts.build_hybrid_rgb_clip import HybridSettings, blend_hybrid_bgr, smoothstep, source_core_weight


def test_smoothstep_has_clamped_smooth_endpoints() -> None:
    values = smoothstep(0.0, 1.0, np.array([-1.0, 0.0, 0.5, 1.0, 2.0], dtype=np.float32))
    assert values.tolist() == [0.0, 0.0, 0.5, 1.0, 1.0]


def test_source_core_weight_excludes_boundary_and_keeps_deep_core() -> None:
    alpha = np.zeros((64, 64), dtype=np.float32)
    alpha[8:56, 8:56] = 1.0
    weight = source_core_weight(alpha, HybridSettings(core_start_px=2.0, core_full_px=8.0))

    assert weight[8, 32] == 0.0
    assert weight[32, 32] == 1.0
    assert weight[0, 0] == 0.0


def test_blend_uses_corridorkey_at_edge_and_source_in_core() -> None:
    source = np.ones((64, 64, 3), dtype=np.float32)
    corridorkey = np.zeros((64, 64, 3), dtype=np.float32)
    alpha = np.zeros((64, 64), dtype=np.float32)
    alpha[8:56, 8:56] = 1.0
    settings = HybridSettings(
        core_start_px=2.0,
        core_full_px=8.0,
        source_despill_strength=0.0,
    )

    hybrid, weight = blend_hybrid_bgr(source, corridorkey, alpha, settings)

    assert weight[8, 32] == 0.0
    assert np.allclose(hybrid[8, 32], corridorkey[8, 32])
    assert weight[32, 32] == 1.0
    assert np.allclose(hybrid[32, 32], source[32, 32])
