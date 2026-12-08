"""
Regression tests for canonical validation metric deduplication and edge cases.
"""

import math
import numpy as np
import pytest

import acucalyx.validation as validation_pkg
from acucalyx.integrations.nnunet_pipeline import NnunetPipelineManager
from acucalyx.validation.challenge_benchmark import calculate_clopper_pearson_1sided_upper
from acucalyx.validation.harness import (
    clopper_pearson_upper_bound,
    compute_brier_score,
    compute_dice_coefficient,
    compute_hd95,
    compute_relative_absolute_volume_difference,
    compute_surface_distances,
    compute_target_localization_error,
    compute_trajectory_angular_error,
    extract_surface_voxels,
)
from acucalyx.validation.procedural_evaluator import compute_exact_clopper_pearson_upper_bound


def test_validation_package_reexports_canonical_metrics():
    """acucalyx.validation re-exports the canonical metric helpers from harness."""
    assert validation_pkg.compute_dice_coefficient is compute_dice_coefficient
    assert validation_pkg.compute_relative_absolute_volume_difference is compute_relative_absolute_volume_difference
    assert validation_pkg.extract_surface_voxels is extract_surface_voxels
    assert validation_pkg.compute_surface_distances is compute_surface_distances
    assert validation_pkg.compute_hd95 is compute_hd95
    assert validation_pkg.compute_target_localization_error is compute_target_localization_error
    assert validation_pkg.compute_trajectory_angular_error is compute_trajectory_angular_error
    assert validation_pkg.clopper_pearson_upper_bound is clopper_pearson_upper_bound
    assert validation_pkg.compute_brier_score is compute_brier_score


def test_canonical_dice_and_surface_distance_edge_cases():
    """Canonical Dice, HD95, and ASSD handle empty masks, non-binary labels, and anisotropic spacing."""
    empty = np.zeros((12, 12, 12), dtype=np.uint8)
    non_empty = np.zeros((12, 12, 12), dtype=np.uint8)
    non_empty[4:8, 4:8, 4:8] = 1

    # Both empty -> 1.0 Dice, default empty penalties for surface distances
    assert compute_dice_coefficient(empty, empty) == 1.0
    assert compute_surface_distances(empty, empty, spacing_mm=(1.0, 1.0, 3.0)) == (999.0, 999.0)
    assert compute_hd95(empty, non_empty, spacing_mm=(1.0, 1.0, 3.0)) == 999.0
    assert compute_hd95(empty, non_empty, spacing_mm=(1.0, 1.0, 3.0), empty_penalty=100.0) == 100.0

    # Non-binary labels (>1) are treated as binary foreground
    labeled = non_empty * 5
    assert compute_dice_coefficient(labeled, non_empty) == 1.0
    assert NnunetPipelineManager.compute_segmentation_dice(labeled, non_empty) == 1.0

    # Anisotropic spacing [row=0.5, col=1.0, slice=4.0]:
    # Shifting by 1 voxel along slice axis (axis 2) must yield 4.0 mm, NOT 0.5 mm.
    ref = np.zeros((16, 16, 16), dtype=np.uint8)
    ref[4:10, 4:10, 4:8] = 1
    pred_slice_shift = np.zeros((16, 16, 16), dtype=np.uint8)
    pred_slice_shift[4:10, 4:10, 5:9] = 1

    spacing = (0.5, 1.0, 4.0)
    hd95_canonical, assd_canonical = compute_surface_distances(pred_slice_shift, ref, spacing_mm=spacing)
    assert hd95_canonical == pytest.approx(4.0, abs=1e-6)
    assert assd_canonical > 0.0

    # NnunetPipelineManager.compute_hd95 must match canonical compute_hd95 on anisotropic spacing
    hd95_nnunet = NnunetPipelineManager.compute_hd95(pred_slice_shift, ref, spacing_mm=spacing)
    assert hd95_nnunet == pytest.approx(hd95_canonical, abs=1e-6)
    assert NnunetPipelineManager.compute_hd95(empty, ref, spacing_mm=spacing) == 100.0


def test_surface_distances_deterministic_on_large_surfaces():
    """Surface subsampling (>3000 surface voxels) is deterministic across repeated calls."""
    # Solid 40x40x40 cube has 6 * 40^2 - edges > 8000 surface voxels
    vol_a = np.zeros((48, 48, 48), dtype=np.uint8)
    vol_b = np.zeros((48, 48, 48), dtype=np.uint8)
    vol_a[4:44, 4:44, 4:44] = 1
    vol_b[4:44, 4:44, 5:45] = 1

    res_1 = compute_surface_distances(vol_a, vol_b, spacing_mm=(1.0, 1.0, 2.5))
    res_2 = compute_surface_distances(vol_a, vol_b, spacing_mm=(1.0, 1.0, 2.5))
    assert res_1 == res_2


def test_surface_subsampling_3001_to_5999_detects_tail_protrusion():
    """Surfaces with 3001..5999 voxels must subsample uniformly across the entire surface, not truncate tail rows."""
    ref = np.zeros((56, 36, 36), dtype=np.uint8)
    ref[4:30, 5:31, 5:31] = 1  # 26x26x26 cube -> 3752 surface voxels

    pred = ref.copy()
    # Add a 15 mm protrusion on the high-row face (ordered past index 3000 in argwhere output)
    pred[30:45, 11:25, 11:25] = 1

    n_ref_surf = len(extract_surface_voxels(ref))
    n_pred_surf = len(extract_surface_voxels(pred))
    assert 3001 <= n_ref_surf <= 5999
    assert 3001 <= n_pred_surf <= 5999

    hd95, assd = compute_surface_distances(pred, ref, spacing_mm=(1.0, 1.0, 1.0))
    assert hd95 >= 10.0
    assert assd > 0.0
    assert compute_hd95(pred, ref, spacing_mm=(1.0, 1.0, 1.0)) == pytest.approx(hd95, abs=1e-6)


def test_clopper_pearson_delegation_and_edge_cases():
    """All Clopper-Pearson entry points match canonical results and fail closed on k >= n."""
    for k, n, conf in [(0, 10, 0.95), (1, 50, 0.95), (3, 20, 0.90), (0, 0, 0.95)]:
        expected = clopper_pearson_upper_bound(failures=k, total=n, confidence=conf)
        assert calculate_clopper_pearson_1sided_upper(k=k, n=n, alpha=1.0 - conf) == pytest.approx(expected)
        assert compute_exact_clopper_pearson_upper_bound(
            k_events=k, n_trials=n, confidence_level=conf
        ) == pytest.approx(expected)

    # Edge case: failures >= total must fail closed with 1.0, never NaN
    for k, n in [(10, 10), (12, 10)]:
        val_canon = clopper_pearson_upper_bound(failures=k, total=n, confidence=0.95)
        val_bench = calculate_clopper_pearson_1sided_upper(k=k, n=n, alpha=0.05)
        val_proc = compute_exact_clopper_pearson_upper_bound(k_events=k, n_trials=n, confidence_level=0.95)
        assert not math.isnan(val_canon)
        assert val_canon == 1.0
        assert val_bench == 1.0
        assert val_proc == 1.0
