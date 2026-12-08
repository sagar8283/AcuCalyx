"""
Unit tests for pipeline JSON artifact provenance, full stone attenuation fields,
and automated segmentation QC integration (T1 PR 6).
"""

import json

import numpy as np
import pytest

from acucalyx import pipeline as pipeline_module
from acucalyx.anatomy.qc import run_segmentation_qc
from acucalyx.anatomy.segmentation import OrganLabel, StructureProvenance
from acucalyx.geometry.coordinates import SpatialOrientation
from acucalyx.pipeline import run_planning_pipeline, segment_heuristic_anatomy
from acucalyx.planning.pareto_optimizer import PlanStatus
from tests.phantom.phantom_generator import generate_synthetic_pcnl_phantom, save_phantom_to_nifti

FAST_CFG = {"monte_carlo_samples": 10, "allow_heuristic_anatomy": True}


@pytest.fixture
def phantom_nifti(tmp_path):
    vol, spatial, _ = generate_synthetic_pcnl_phantom(
        grid_shape=(72, 72, 56),
        spacing_mm=(1.0, 1.0, 1.0),
        stone_radius_mm=5.0,
        noise_sigma_hu=2.0,
    )
    path = tmp_path / "phantom.nii.gz"
    save_phantom_to_nifti(vol, spatial, path)
    return path


def test_artifacts_exist_with_expected_provenance_pcs_stone_and_qc_keys(phantom_nifti, tmp_path):
    out_dir = tmp_path / "out_artifacts"
    res = run_planning_pipeline(
        phantom_nifti,
        out_dir,
        side="left",
        config={"is_contrast_enhanced": True, **FAST_CFG},
    )
    assert res.status == "SUCCESS"

    # 1. provenance.json
    prov = json.loads((out_dir / "provenance.json").read_text())
    assert "input_data_sha256" in prov and len(prov["input_data_sha256"]) == 64
    assert "provenance_hash_sha256" in prov and len(prov["provenance_hash_sha256"]) == 64

    # 2. pcs_visibility.json
    pcs = json.loads((out_dir / "pcs_visibility.json").read_text())
    assert pcs["state"] == res.pcs_visibility.state.value
    assert isinstance(pcs["reasons"], list) and len(pcs["reasons"]) >= 1
    assert pcs["is_contrast_enhanced"] is True

    # 3. stones.json (all StoneAttenuationProfile + existing morphometry keys)
    stones = json.loads((out_dir / "stones.json").read_text())
    assert len(stones) >= 1
    expected_stone_keys = {
        "stone_id",
        "volume_mm3",
        "max_feret_diameter_mm",
        "centroid_lps_mm",
        "bounding_box_span_mm",
        "tier",
        "mean_hu",
        "median_hu",
        "peak_hu",
        "std_hu",
        "min_hu",
        "fraction_low_under_500hu",
        "fraction_intermediate_500_1000hu",
        "fraction_high_over_1000hu",
        "composition_inference",
    }
    assert expected_stone_keys.issubset(stones[0].keys())

    # 4. quality.json (existing keys preserved + additive segmentation_qc)
    quality = json.loads((out_dir / "quality.json").read_text())
    assert quality["passed"] is True
    assert "segmentation_qc" in quality
    for key in ("kidney_left", "colon", "pleural_recess", "rib_bone"):
        assert key in quality["segmentation_qc"]
        assert "boundary_gradient_sharpness" in quality["segmentation_qc"][key]
        assert "quality_score" in quality["segmentation_qc"][key]


def test_boundary_gradient_sharpness_influences_qc_quality_score():
    spatial = SpatialOrientation.from_dicom_parameters(
        image_orientation_patient=[1.0, 0.0, 0.0, 0.0, 1.0, 0.0],
        image_position_patient=[0.0, 0.0, 0.0],
        pixel_spacing=[5.0, 5.0],
        slice_spacing=5.0,
    )
    # 10x10x10 voxels * 125 mm3/voxel = 125,000 mm3 (within adult kidney bounds 70k-320k mm3)
    mask = np.zeros((20, 20, 20), dtype=bool)
    mask[5:15, 5:15, 5:15] = True

    sharp_ct = np.full((20, 20, 20), -100.0, dtype=np.float32)
    sharp_ct[mask] = 100.0

    flat_ct = np.full((20, 20, 20), 40.0, dtype=np.float32)

    qc_sharp = run_segmentation_qc(OrganLabel.KIDNEY_LEFT, mask, spatial, ct_volume_hu=sharp_ct)
    qc_flat = run_segmentation_qc(OrganLabel.KIDNEY_LEFT, mask, spatial, ct_volume_hu=flat_ct)

    assert qc_sharp.is_volume_plausible is True
    assert qc_flat.is_volume_plausible is True
    assert qc_sharp.boundary_gradient_sharpness > qc_flat.boundary_gradient_sharpness
    assert qc_sharp.quality_score > qc_flat.quality_score


def test_qc_empty_or_implausible_required_structure_fails_closed(phantom_nifti, tmp_path, monkeypatch):
    # Case A: EMPTY_MASK on required colon fails closed even when allow_heuristic_anatomy=True
    def seg_empty_colon(volume_hu, spatial_orientation, target_side="left", **kwargs):
        masks = segment_heuristic_anatomy(volume_hu, spatial_orientation, target_side=target_side, **kwargs)
        masks.set_mask(OrganLabel.COLON, np.zeros_like(volume_hu, dtype=bool))
        return masks

    monkeypatch.setattr(pipeline_module, "segment_heuristic_anatomy", seg_empty_colon)
    res_empty = run_planning_pipeline(
        phantom_nifti,
        tmp_path / "out_empty_qc",
        side="left",
        config=dict(FAST_CFG),
    )
    assert res_empty.status == PlanStatus.NO_PLAN_UNSUPPORTED_ANATOMY.value
    q_empty = json.loads((tmp_path / "out_empty_qc" / "quality.json").read_text())
    assert "EMPTY_MASK" in q_empty["segmentation_qc"]["colon"]["qc_flags"]

    # Case B: Implausible volume with clinical provenance (no heuristic override) -> NO_PLAN_UNSUPPORTED_ANATOMY
    def seg_clinical_prov_undersized(volume_hu, spatial_orientation, target_side="left", **kwargs):
        masks = segment_heuristic_anatomy(volume_hu, spatial_orientation, target_side=target_side, **kwargs)
        prov = StructureProvenance(
            organ_label="clinical",
            tier="TIER1_BROAD_HAZARD",
            source_backend="TotalSegmentator_v2",
            model_version="2.2.0",
            model_hash_sha256="N/A",
            training_dataset_id="TotalSegmentator_Dataset_v2",
            visibility_state="DIRECTLY_VISUALIZED",
            segmentation_status="AUTOMATED_NEURAL",
            confidence_qc_score=0.95,
        )
        for lbl in [
            OrganLabel.KIDNEY_LEFT,
            OrganLabel.COLON,
            OrganLabel.RIB_LEFT_11,
            OrganLabel.RIB_LEFT_12,
        ]:
            masks.set_mask(lbl, masks.get_mask(lbl), prov)
        return masks

    monkeypatch.setattr(pipeline_module, "segment_heuristic_anatomy", seg_clinical_prov_undersized)
    res_implausible = run_planning_pipeline(
        phantom_nifti,
        tmp_path / "out_implausible_qc",
        side="left",
        config={"monte_carlo_samples": 10},
    )
    assert res_implausible.status == PlanStatus.NO_PLAN_UNSUPPORTED_ANATOMY.value
    q_impl = json.loads((tmp_path / "out_implausible_qc" / "quality.json").read_text())
    assert q_impl["segmentation_qc"]["kidney_left"]["is_volume_plausible"] is False
