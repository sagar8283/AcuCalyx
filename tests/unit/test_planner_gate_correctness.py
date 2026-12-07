"""
Unit tests for planner gate correctness (T1 PR 5):
- 0.0 mm clearance rejected vs 0.1 mm accepted
- Provenance-based anatomy_supported gate (HEURISTIC_FALLBACK fails closed unless overridden)
- Independent deterministic Monte Carlo stream seeds per (candidate_id, hazard_name)
- Post-Monte Carlo uncertainty gate excluding high collision_probability survivors
"""

import json

import numpy as np
import pytest

from acucalyx import pipeline as pipeline_module
from acucalyx.anatomy.segmentation import OrganLabel, StructureProvenance
from acucalyx.pipeline import derive_mc_seed, run_planning_pipeline, segment_heuristic_anatomy
from acucalyx.planning.pareto_optimizer import (
    CandidateTrajectory,
    PlanStatus,
    hard_gate_violations,
    is_candidate_safe,
    optimize_pcnl_access_candidates,
)
from acucalyx.uncertainty.monte_carlo import MonteCarloRiskAssessment
from tests.phantom.phantom_generator import generate_synthetic_pcnl_phantom, save_phantom_to_nifti

FAST_CFG = {"monte_carlo_samples": 10}


def _make_candidate(cand_id: str, min_clearance_mm: float) -> CandidateTrajectory:
    return CandidateTrajectory(
        candidate_id=cand_id,
        target_calyx_name="LOWER_POLE_POSTERIOR",
        entry_point_lps=np.array([50.0, 20.0, 35.0]),
        target_point_lps=np.array([22.0, 14.0, 38.0]),
        tract_length_mm=60.0,
        min_effective_clearance_mm=min_clearance_mm,
        hazard_evaluations=[],
        reachable_stone_fraction=1.0,
        required_scope_deflection_deg=15.0,
        access_rib_classification="SUBCOSTAL",
        is_pareto_optimal=False,
        confidence_tier="HIGH",
    )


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


def test_zero_clearance_rejected_and_positive_tenth_mm_accepted():
    zero_cand = _make_candidate("CAND_ZERO", 0.0)
    safe_cand = _make_candidate("CAND_SAFE", 0.1)

    assert is_candidate_safe(zero_cand) is False
    assert len(hard_gate_violations(zero_cand)) == 1
    assert is_candidate_safe(safe_cand) is True
    assert hard_gate_violations(safe_cand) == []

    res_zero = optimize_pcnl_access_candidates([zero_cand])
    assert res_zero.status == PlanStatus.NO_PLAN_CRITICAL_HAZARD
    assert res_zero.pareto_candidates == []
    assert len(res_zero.rejected_candidates) == 1

    res_safe = optimize_pcnl_access_candidates([safe_cand])
    assert res_safe.status == PlanStatus.PLAN_AVAILABLE
    assert len(res_safe.pareto_candidates) == 1


def test_heuristic_fallback_provenance_fails_closed_unless_overridden(phantom_nifti, tmp_path, monkeypatch):
    def seg_heuristic_with_prov(volume_hu, spatial_orientation, target_side="left", **kwargs):
        masks = segment_heuristic_anatomy(volume_hu, spatial_orientation, target_side=target_side, **kwargs)
        prov = StructureProvenance(
            organ_label="heuristic",
            tier="SYNTHETIC_FALLBACK",
            source_backend="Heuristic",
            model_version="1.0",
            model_hash_sha256="N/A",
            training_dataset_id="N/A",
            visibility_state="ESTIMATED_PRIOR",
            segmentation_status="HEURISTIC_FALLBACK",
            confidence_qc_score=0.5,
        )
        for lbl in [
            OrganLabel.KIDNEY_LEFT,
            OrganLabel.COLON,
            OrganLabel.RIB_LEFT_11,
            OrganLabel.RIB_LEFT_12,
        ]:
            masks.set_mask(lbl, masks.get_mask(lbl), prov)
        return masks

    monkeypatch.setattr(pipeline_module, "segment_heuristic_anatomy", seg_heuristic_with_prov)

    res_strict = run_planning_pipeline(
        phantom_nifti, tmp_path / "out_strict", side="left", config=dict(FAST_CFG)
    )
    assert res_strict.status == PlanStatus.NO_PLAN_UNSUPPORTED_ANATOMY.value
    assert res_strict.candidates == []

    res_demo = run_planning_pipeline(
        phantom_nifti, tmp_path / "out_demo", side="left", config={"demo_mode": True, **FAST_CFG}
    )
    assert res_demo.status == "SUCCESS"

    res_override = run_planning_pipeline(
        phantom_nifti,
        tmp_path / "out_override",
        side="left",
        config={"allow_heuristic_anatomy": True, **FAST_CFG},
    )
    assert res_override.status == "SUCCESS"


def test_monte_carlo_seeds_differ_per_hazard_and_candidate_and_reproduce(phantom_nifti, tmp_path, monkeypatch):
    s_c1_col = derive_mc_seed(42, "CAND_001", "colon")
    s_c1_pl = derive_mc_seed(42, "CAND_001", "pleural_recess")
    s_c2_col = derive_mc_seed(42, "CAND_002", "colon")

    assert s_c1_col == derive_mc_seed(42, "CAND_001", "colon")
    assert len({s_c1_col, s_c1_pl, s_c2_col}) == 3

    seen_seeds = []
    real_mc = pipeline_module.run_monte_carlo_clearance_analysis

    def spy_mc(*args, **kwargs):
        seen_seeds.append((kwargs["hazard_name"], kwargs["random_seed"]))
        return real_mc(*args, **kwargs)

    monkeypatch.setattr(pipeline_module, "run_monte_carlo_clearance_analysis", spy_mc)

    cfg = {"allow_heuristic_anatomy": True, "random_seed": 77, **FAST_CFG}
    run_planning_pipeline(phantom_nifti, tmp_path / "out_a", side="left", config=cfg)
    run_a = list(seen_seeds)
    seen_seeds.clear()
    run_planning_pipeline(phantom_nifti, tmp_path / "out_b", side="left", config=cfg)
    run_b = list(seen_seeds)

    assert run_a == run_b
    assert len(run_a) >= 2
    assert len({seed for _, seed in run_a}) == len(run_a)


def test_uncertainty_gate_excludes_high_collision_survivor_and_halts_when_all_excluded(
    phantom_nifti, tmp_path, monkeypatch
):
    def fake_mc_partial(*args, **kwargs):
        traj = kwargs["trajectory"]
        hazard_name = kwargs["hazard_name"]
        # Reject only trajectories with positive X component >= 45 or first call deterministically
        p_col = 0.25 if (hazard_name == "colon" and traj.start_point[0] > 40.0) else 0.0
        return MonteCarloRiskAssessment(
            hazard_name=hazard_name,
            num_iterations=10,
            collision_probability=p_col,
            nominal_clearance_mm=5.0,
            percentile_5th_clearance_mm=1.0,
            mean_perturbed_clearance_mm=4.0,
            risk_category="CRITICAL" if p_col > 0.05 else "LOW",
        )

    # First verify all-excluded -> NO_PLAN_UNCERTAINTY_EXCEEDED
    def fake_mc_all_unsafe(*args, **kwargs):
        return MonteCarloRiskAssessment(
            hazard_name=kwargs["hazard_name"],
            num_iterations=10,
            collision_probability=0.12,
            nominal_clearance_mm=2.0,
            percentile_5th_clearance_mm=0.0,
            mean_perturbed_clearance_mm=1.5,
            risk_category="CRITICAL",
        )

    monkeypatch.setattr(pipeline_module, "run_monte_carlo_clearance_analysis", fake_mc_all_unsafe)
    res_all = run_planning_pipeline(
        phantom_nifti,
        tmp_path / "out_all_excluded",
        side="left",
        config={"allow_heuristic_anatomy": True, "max_collision_probability": 0.05, **FAST_CFG},
    )
    assert res_all.status == PlanStatus.NO_PLAN_UNCERTAINTY_EXCEEDED.value
    assert res_all.candidates == []
    assert len(res_all.excluded_for_uncertainty) >= 1
    assert all(e["collision_probability"] == pytest.approx(0.12) for e in res_all.excluded_for_uncertainty)

    exclusions_json = json.loads((tmp_path / "out_all_excluded" / "uncertainty_exclusions.json").read_text())
    assert exclusions_json["status"] == PlanStatus.NO_PLAN_UNCERTAINTY_EXCEEDED.value
    assert len(exclusions_json["excluded_for_uncertainty"]) == len(res_all.excluded_for_uncertainty)

    # Next verify partial exclusion keeps safe survivors and records excluded ones
    seen_cands = []

    def fake_mc_first_unsafe(*args, **kwargs):
        # Identify first candidate by its unique (start_point, end_point) tuple
        traj = kwargs["trajectory"]
        key = (tuple(np.round(traj.start_point, 3)), tuple(np.round(traj.end_point, 3)))
        if key not in seen_cands:
            seen_cands.append(key)
        p_col = 0.20 if (key == seen_cands[0] and kwargs["hazard_name"] == "colon") else 0.0
        return MonteCarloRiskAssessment(
            hazard_name=kwargs["hazard_name"],
            num_iterations=10,
            collision_probability=p_col,
            nominal_clearance_mm=5.0,
            percentile_5th_clearance_mm=1.0,
            mean_perturbed_clearance_mm=4.0,
            risk_category="CRITICAL" if p_col > 0.05 else "LOW",
        )

    monkeypatch.setattr(pipeline_module, "run_monte_carlo_clearance_analysis", fake_mc_first_unsafe)
    res_partial = run_planning_pipeline(
        phantom_nifti,
        tmp_path / "out_partial",
        side="left",
        config={"allow_heuristic_anatomy": True, "max_collision_probability": 0.05, **FAST_CFG},
    )
    if len(seen_cands) > 1:
        assert res_partial.status == "SUCCESS"
        assert len(res_partial.excluded_for_uncertainty) == 1
        excluded_id = res_partial.excluded_for_uncertainty[0]["candidate_id"]
        assert all(c.candidate_id != excluded_id for c in res_partial.candidates)
