"""
Tests for hazard coverage (liver, spleen, intercostal NV bundle), fail-closed missing
hazard segmentation, and quality-gate-derived contrast flag (T1 PR 4).
"""

import logging
from types import SimpleNamespace

import numpy as np
import pytest

from acucalyx import pipeline as pipeline_module
from acucalyx.anatomy.segmentation import OrganLabel
from acucalyx.ingestion.quality_gate import QualityGateResult
from acucalyx.pipeline import run_planning_pipeline, segment_heuristic_anatomy
from acucalyx.planning.pareto_optimizer import PlanStatus, optimize_pcnl_access_candidates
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


@pytest.mark.parametrize(
    "organ_label,hazard_name",
    [
        (OrganLabel.LIVER, "liver"),
        (OrganLabel.SPLEEN, "spleen"),
        (OrganLabel.INTERCOSTAL_NV_BUNDLE_LEFT, "intercostal_nv_bundle"),
    ],
)
def test_trajectory_through_visceral_or_nv_hazard_is_rejected(
    phantom_nifti, tmp_path, monkeypatch, organ_label, hazard_name
):
    """
    A trajectory intersecting liver, spleen, or intercostal NV bundle must report
    is_intersecting=True, effective_clearance_mm <= 0, and be rejected by the optimizer.
    """
    def seg_with_blocking_hazard(volume_hu, spatial_orientation, target_side="left", **kwargs):
        masks = segment_heuristic_anatomy(volume_hu, spatial_orientation, target_side=target_side, **kwargs)
        # Place the hazard across the kidney envelope so every candidate trajectory intersects it.
        kidney = masks.get_kidney_mask(side=target_side)
        masks.set_mask(organ_label, kidney.copy())
        return masks

    captured_candidates = []
    captured_results = []

    def spy_optimize(*args, **kwargs):
        captured_candidates.extend(kwargs["candidates"])
        res = optimize_pcnl_access_candidates(*args, **kwargs)
        captured_results.append(res)
        return res

    monkeypatch.setattr(pipeline_module, "segment_heuristic_anatomy", seg_with_blocking_hazard)
    monkeypatch.setattr(pipeline_module, "optimize_pcnl_access_candidates", spy_optimize)

    res = run_planning_pipeline(
        phantom_nifti,
        tmp_path / f"out_{hazard_name}",
        side="left",
        config={"min_clearance_threshold_mm": 1.0, **FAST_CFG},
    )

    assert captured_candidates, "Expected candidate trajectories to be evaluated"
    for cand in captured_candidates:
        matching = [h for h in cand.hazard_evaluations if h.hazard_name == hazard_name]
        assert len(matching) == 1
        assert matching[0].is_intersecting is True
        assert matching[0].effective_clearance_mm <= 0.0

    assert captured_results[0].status == PlanStatus.NO_PLAN_CRITICAL_HAZARD
    assert res.status == PlanStatus.NO_PLAN_CRITICAL_HAZARD.value
    assert res.candidates == []


def test_missing_colon_mask_fails_closed_with_unsupported_anatomy(phantom_nifti, tmp_path, monkeypatch):
    """
    Missing colon segmentation (without demo_mode or allow_missing_hazards) must record
    'colon' in missing_hazards and return NO_PLAN_UNSUPPORTED_ANATOMY.
    """
    def seg_without_colon(volume_hu, spatial_orientation, target_side="left", **kwargs):
        masks = segment_heuristic_anatomy(volume_hu, spatial_orientation, target_side=target_side, **kwargs)
        masks.set_mask(OrganLabel.COLON, np.zeros_like(volume_hu, dtype=bool))
        return masks

    captured_candidates = []

    def spy_optimize(*args, **kwargs):
        captured_candidates.extend(kwargs["candidates"])
        return optimize_pcnl_access_candidates(*args, **kwargs)

    monkeypatch.setattr(pipeline_module, "segment_heuristic_anatomy", seg_without_colon)
    monkeypatch.setattr(pipeline_module, "optimize_pcnl_access_candidates", spy_optimize)

    res = run_planning_pipeline(
        phantom_nifti,
        tmp_path / "out_missing_colon",
        side="left",
        config=dict(FAST_CFG),
    )

    assert "colon" in res.missing_hazards
    assert res.status == PlanStatus.NO_PLAN_UNSUPPORTED_ANATOMY.value
    assert res.candidates == []
    assert captured_candidates
    assert all(c.confidence_tier == "LOW" for c in captured_candidates)


def test_all_required_hazards_missing_never_fabricates_50mm(phantom_nifti, tmp_path, monkeypatch):
    """When all required hazards are missing, min_effective_clearance_mm must be 0.0, never 50.0."""
    def seg_no_hazards(volume_hu, spatial_orientation, target_side="left", **kwargs):
        masks = segment_heuristic_anatomy(volume_hu, spatial_orientation, target_side=target_side, **kwargs)
        empty = np.zeros_like(volume_hu, dtype=bool)
        masks.set_mask(OrganLabel.COLON, empty)
        masks.set_mask(OrganLabel.PLEURAL_ENVELOPE_LEFT, empty)
        masks.set_mask(OrganLabel.RIB_LEFT_11, empty)
        masks.set_mask(OrganLabel.RIB_LEFT_12, empty)
        masks.set_mask(OrganLabel.INTERCOSTAL_NV_BUNDLE_LEFT, empty)
        return masks

    captured_candidates = []

    def spy_optimize(*args, **kwargs):
        captured_candidates.extend(kwargs["candidates"])
        return optimize_pcnl_access_candidates(*args, **kwargs)

    monkeypatch.setattr(pipeline_module, "segment_heuristic_anatomy", seg_no_hazards)
    monkeypatch.setattr(pipeline_module, "optimize_pcnl_access_candidates", spy_optimize)

    res = run_planning_pipeline(
        phantom_nifti,
        tmp_path / "out_no_hazards",
        side="left",
        config=dict(FAST_CFG),
    )

    assert res.missing_hazards == ["colon", "pleural_recess", "rib_bone"]
    assert res.status == PlanStatus.NO_PLAN_UNSUPPORTED_ANATOMY.value
    assert captured_candidates
    assert all(c.min_effective_clearance_mm == 0.0 for c in captured_candidates)
    assert all(c.confidence_tier == "LOW" for c in captured_candidates)


@pytest.mark.parametrize(
    "override_cfg",
    [
        {"demo_mode": True},
        {"allow_missing_hazards": True, "allow_heuristic_anatomy": True},
    ],
)
def test_missing_hazard_override_logs_warning_and_allows_planning(
    phantom_nifti, tmp_path, monkeypatch, caplog, override_cfg
):
    """
    demo_mode=True or allow_missing_hazards=True with a missing required hazard logs a
    warning and allows planning to proceed without NO_PLAN_UNSUPPORTED_ANATOMY.
    """
    def seg_without_colon(volume_hu, spatial_orientation, target_side="left", **kwargs):
        masks = segment_heuristic_anatomy(volume_hu, spatial_orientation, target_side=target_side, **kwargs)
        masks.set_mask(OrganLabel.COLON, np.zeros_like(volume_hu, dtype=bool))
        return masks

    monkeypatch.setattr(pipeline_module, "segment_heuristic_anatomy", seg_without_colon)

    out_name = "demo_mode" if override_cfg.get("demo_mode") else "allow_missing_hazards"
    with caplog.at_level(logging.WARNING, logger="acucalyx.pipeline"):
        res = run_planning_pipeline(
            phantom_nifti,
            tmp_path / f"out_{out_name}",
            side="left",
            config={**override_cfg, "monte_carlo_samples": 10},
        )

    assert res.missing_hazards == ["colon"]
    assert res.status != PlanStatus.NO_PLAN_UNSUPPORTED_ANATOMY.value
    assert any("colon" in rec.message for rec in caplog.records)


def test_dicom_contrast_flag_from_quality_gate_reaches_visibility_gate(tmp_path, monkeypatch):
    """
    A DICOM series whose quality_gate reports is_contrast_enhanced=True must pass
    is_contrast_enhanced=True to classify_collecting_system_visibility even if cfg sets False.
    """
    vol, spatial, _ = generate_synthetic_pcnl_phantom(
        grid_shape=(72, 72, 56),
        spacing_mm=(1.0, 1.0, 1.0),
        stone_radius_mm=5.0,
        noise_sigma_hu=2.0,
    )
    dicom_dir = tmp_path / "contrast_dicom"
    dicom_dir.mkdir()

    qg = QualityGateResult(
        passed=True,
        rejection_reasons=[],
        warnings=[],
        geometry_score=1.0,
        resolution_score=1.0,
        overall_quality_tier="HIGH",
        slice_thickness_mm=1.0,
        pixel_spacing_mm=(1.0, 1.0),
        slice_spacing_mm=1.0,
        is_contrast_enhanced=True,
        reconstruction_kernel="STANDARD",
    )
    fake_dicom = SimpleNamespace(
        volume_hu=vol,
        spatial_orientation=spatial,
        quality_gate=qg,
        metadata=SimpleNamespace(
            series_sha256="abc123",
            study_instance_uid="1.2.3",
            series_instance_uid="1.2.3.4",
        ),
    )

    seen_contrast_flags = []
    real_classify = pipeline_module.classify_collecting_system_visibility

    def spy_classify(*args, **kwargs):
        seen_contrast_flags.append(kwargs.get("is_contrast_enhanced"))
        return real_classify(*args, **kwargs)

    monkeypatch.setattr(pipeline_module, "load_dicom_series", lambda *a, **kw: fake_dicom)
    monkeypatch.setattr(pipeline_module, "classify_collecting_system_visibility", spy_classify)

    run_planning_pipeline(
        dicom_dir,
        tmp_path / "out_dicom",
        side="left",
        config={"is_contrast_enhanced": False, **FAST_CFG},
    )

    assert seen_contrast_flags == [True]
