"""
Regression tests for pipeline crash / axis-order fixes (T1 PR 1).

Each test fails on the pre-fix code:
- config=None crashed at the end of an otherwise successful run
- stone detection fell back to an unmasked whole-volume search (bone detected as stone)
- TotalSegmentator masks ([Z, Y, X]) were applied to a [row, col, slice] volume
"""

import numpy as np
import pytest
import nibabel as nib

from tests.phantom.phantom_generator import generate_synthetic_pcnl_phantom, save_phantom_to_nifti
from acucalyx import pipeline as pipeline_module
from acucalyx.pipeline import run_planning_pipeline
from acucalyx.integrations.totalsegmentator_adapter import TotalSegmentatorAdapter

FAST_CFG = {"monte_carlo_samples": 20, "allow_heuristic_anatomy": True}


@pytest.fixture
def small_phantom_nifti(tmp_path):
    vol, spatial, _ = generate_synthetic_pcnl_phantom(
        grid_shape=(72, 72, 56), spacing_mm=(1.0, 1.0, 1.0), stone_radius_mm=5.0, noise_sigma_hu=2.0
    )
    path = tmp_path / "phantom.nii.gz"
    save_phantom_to_nifti(vol, spatial, path)
    return path


def test_pipeline_accepts_config_none(small_phantom_nifti, tmp_path):
    """`config=None` (the documented default) must not raise AttributeError and fails closed on heuristic anatomy."""
    res = run_planning_pipeline(small_phantom_nifti, tmp_path / "out", side="left", config=None)
    assert res.status == "NO_PLAN_UNSUPPORTED_ANATOMY"


def test_stone_detection_is_never_run_unmasked(small_phantom_nifti, tmp_path, monkeypatch):
    """
    When nothing is found inside the kidney envelope the pipeline must continue with an empty
    stone list. It must NOT re-run detection with kidney_mask=None, which would classify ribs
    and vertebrae (>400 HU) as renal calculi.
    """
    calls = []

    def spy(ct_volume_hu, spatial_orientation, kidney_mask=None, **kwargs):
        calls.append(kidney_mask)
        return []

    monkeypatch.setattr(pipeline_module, "detect_stone_candidates", spy)
    res = run_planning_pipeline(small_phantom_nifti, tmp_path / "out", side="left", config=dict(FAST_CFG))

    assert len(calls) == 1, "stone detection must run exactly once (no whole-volume fallback)"
    assert calls[0] is not None, "stone detection must always be restricted by a kidney mask"
    assert res.stones == []
    assert res.status == "SUCCESS"


def test_totalsegmentator_path_handles_non_cubic_volume(tmp_path):
    """
    TotalSegmentator arrays are [Z, Y, X]; the pipeline volume is [row, col, slice]. On a
    non-cubic volume the unaligned masks raised IndexError (or silently mis-masked cubic ones).
    """
    vol, spatial, _ = generate_synthetic_pcnl_phantom(
        grid_shape=(80, 64, 48), spacing_mm=(1.0, 1.0, 1.0), stone_radius_mm=5.0, noise_sigma_hu=2.0
    )
    path = tmp_path / "non_cubic.nii.gz"
    save_phantom_to_nifti(vol, spatial, path)

    res = run_planning_pipeline(
        path, tmp_path / "out", side="left",
        config={"demo_mode": True, **FAST_CFG},
        segmentation_method="TOTALSEGMENTATOR",
    )
    assert res.status in ("SUCCESS", "NO_PLAN_CRITICAL_HAZARD")


class TestTotalSegmentatorAxisAlignment:
    SHAPE = (30, 20, 10)  # deliberately non-cubic [row, col, slice]

    def test_in_memory_array_keeps_input_layout(self):
        out = TotalSegmentatorAdapter().segment_volume(np.zeros(self.SHAPE, np.float32), force_mock=True)
        assert out.array_axis_order == "INPUT"
        assert out.kidney_mask.shape == self.SHAPE
        aligned = out.align_to_voxel_order(self.SHAPE)
        assert aligned.kidney_mask.shape == self.SHAPE
        np.testing.assert_array_equal(aligned.kidney_mask, out.kidney_mask)

    def test_file_input_is_zyx_and_realigned(self, tmp_path):
        path = tmp_path / "vol.nii.gz"
        nib.save(nib.Nifti1Image(np.zeros(self.SHAPE, np.float32), np.eye(4)), str(path))

        out = TotalSegmentatorAdapter().segment_volume(path, force_mock=True)
        assert out.array_axis_order == "ZYX"
        assert out.kidney_mask.shape == self.SHAPE[::-1]

        aligned = out.align_to_voxel_order(self.SHAPE)
        assert aligned.kidney_mask.shape == self.SHAPE
        np.testing.assert_array_equal(aligned.kidney_mask, np.transpose(out.kidney_mask, (2, 1, 0)))
        for name, mask in aligned.hazard_masks.items():
            assert mask.shape == self.SHAPE, name

    def test_shape_mismatch_fails_closed(self):
        out = TotalSegmentatorAdapter().segment_volume(np.zeros(self.SHAPE, np.float32), force_mock=True)
        with pytest.raises(ValueError, match="cannot be aligned"):
            out.align_to_voxel_order((31, 20, 10))
