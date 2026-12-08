"""
Regression tests for endoscopy calyx alias normalization and mask centerline extraction (T1 PR 8).
"""

from dataclasses import replace

import numpy as np
import pytest

from acucalyx.endoscopy import (
    StoneAccessClass,
    StoneBurdenUnit,
    WorkingChannelTool,
    build_procedural_collecting_system_graph,
    evaluate_flexible_kinematic_reachability,
    evaluate_geometric_stone_coverage,
    evaluate_trajectory_reachability,
    extract_centerline_from_mask,
    generate_endoluminal_rehearsal_trajectory,
    get_endoscope_profile,
    normalize_calyx_id,
)
from acucalyx.geometry.coordinates import SpatialOrientation
from acucalyx.planning.target_candidates import CalyxGroup


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("LP", "LP"),
        ("lp", "LP"),
        ("  LA ", "LA"),
        ("MP", "MP"),
        ("MA", "MA"),
        ("UP", "UP"),
        ("UA", "UA"),
        (CalyxGroup.POSTERIOR_LOWER, "LP"),
        (CalyxGroup.POSTERIOR_UPPER, "UP"),
        (CalyxGroup.POSTERIOR_MIDDLE, "MP"),
        (CalyxGroup.ANTERIOR_LOWER, "LA"),
        (CalyxGroup.ANTERIOR_MIDDLE, "MA"),
        (CalyxGroup.ANTERIOR_UPPER, "UA"),
        ("LOWER_POLE_POSTERIOR", "LP"),
        ("interpolar-anterior", "MA"),
        ("Middle Posterior Calyx", "MP"),
        ("upper/posterior", "UP"),
        ("lower_pole_anterior_calyx", "LA"),
        ("Upper Pole Anterior", "UA"),
        ("CUSTOM_CALYX_7", "CUSTOM_CALYX_7"),
    ],
)
def test_normalize_calyx_id_variants_and_custom_ids(raw, expected):
    assert normalize_calyx_id(raw) == expected


def test_endoscopy_APIs_accept_calyx_aliases_end_to_end():
    graph = build_procedural_collecting_system_graph("CASE_ALIAS")
    sheath_tip = graph.nodes["APEX_LP"].position_lps_mm
    tract_dir = np.array([1.0, 0.0, 0.0])
    scope = get_endoscope_profile("BOSTON_SCI_LITHOVUE")

    # 1. get_path_points
    pts_canon = graph.get_path_points("LP", "MP")
    pts_alias = graph.get_path_points("LOWER_POLE_POSTERIOR", "Middle Posterior Calyx")
    np.testing.assert_allclose(pts_alias, pts_canon)

    # 2. evaluate_flexible_kinematic_reachability
    res_flex = evaluate_flexible_kinematic_reachability(
        graph=graph,
        entered_calyx_id="Lower Posterior Calyx",
        target_calyx_id="mid-pole/posterior",
        sheath_tip_lps=sheath_tip,
        tract_unit_vector=tract_dir,
        scope=scope,
        tool=WorkingChannelTool.EMPTY,
    )
    assert res_flex.calyx_id == "MP"
    assert res_flex.entry_calyx_id == "LP"

    # 3. evaluate_trajectory_reachability
    report = evaluate_trajectory_reachability(
        graph=graph,
        trajectory_id="TRAJ_1",
        entered_calyx_id=CalyxGroup.POSTERIOR_LOWER.value,
        sheath_tip_lps=sheath_tip,
        tract_unit_vector=tract_dir,
        instrument_model_id="BOSTON_SCI_LITHOVUE",
    )
    assert report.entered_calyx_id == "LP"
    assert "MP" in report.calyx_results

    # 4. generate_endoluminal_rehearsal_trajectory
    rehearsal = generate_endoluminal_rehearsal_trajectory(
        graph=graph,
        trajectory_id="TRAJ_1",
        entered_calyx_id="lower_posterior",
        target_calyx_id="upper-pole-posterior",
        sheath_tip_lps=sheath_tip,
        tract_unit_vector=tract_dir,
        instrument_model_id="BOSTON_SCI_LITHOVUE",
    )
    assert rehearsal.entered_calyx_id == "LP"
    assert rehearsal.target_calyx_id == "UP"
    assert len(rehearsal.keyframes) >= 8

    # 5. evaluate_geometric_stone_coverage
    stone = StoneBurdenUnit(
        stone_id="S1",
        calyx_id="Middle Posterior Calyx",
        volume_mm3=120.0,
        max_caliper_mm=6.0,
        centroid_lps_mm=graph.nodes["APEX_MP"].position_lps_mm,
    )
    cov_map = evaluate_geometric_stone_coverage(
        reachability_report=report,
        stones=[stone],
        graph=graph,
    )
    assert len(cov_map.stone_items) == 1
    assert cov_map.stone_items[0].calyx_id == "Middle Posterior Calyx"


def test_extract_centerline_from_mask_anisotropic_lps_and_fail_closed():
    # Anisotropic [row, col, slice] grid with non-zero origin and non-unit slice spacing[2] = 2.5 mm
    spatial = SpatialOrientation.from_dicom_parameters(
        image_orientation_patient=[1.0, 0.0, 0.0, 0.0, 1.0, 0.0],
        image_position_patient=[-20.0, 10.0, -30.0],
        pixel_spacing=[1.5, 1.0],  # row_sp=1.5, col_sp=1.0
        slice_spacing=2.5,
    )

    # Empty, None, 2D, and below-min_voxels masks fail closed cleanly
    assert extract_centerline_from_mask(None, spatial).shape == (0, 3)
    assert extract_centerline_from_mask(np.ones((10, 10), dtype=bool), spatial).shape == (0, 3)
    assert extract_centerline_from_mask(np.zeros((20, 20, 20), dtype=bool), spatial).shape == (0, 3)
    tiny = np.zeros((20, 20, 20), dtype=bool)
    tiny[5:7, 5:7, 5] = True  # 4 voxels < min_voxels=10
    assert extract_centerline_from_mask(tiny, spatial, min_voxels=10).shape == (0, 3)

    # Tubular mask running along slice axis (k in 2..17) at row=10..13, col=8..11
    mask = np.zeros((24, 24, 20), dtype=bool)
    mask[9:13, 8:12, 2:18] = True

    cl = extract_centerline_from_mask(mask, spatial, min_voxels=10)
    assert cl.ndim == 2 and cl.shape[1] == 3
    assert len(cl) >= 8

    # Verify Z-coordinates are strictly monotonic (either ascending or descending) and match LPS bounds
    z_vals = cl[:, 2]
    dz = np.diff(z_vals)
    assert np.all(dz >= -1e-6) or np.all(dz <= 1e-6)
    z_min_expected = spatial.voxel_to_physical([10.5, 9.5, 2.0])[2]
    z_max_expected = spatial.voxel_to_physical([10.5, 9.5, 17.0])[2]
    assert np.min(z_vals) >= z_min_expected - 2.5
    assert np.max(z_vals) <= z_max_expected + 2.5

    # Verify X, Y stay centered on the tube in physical LPS space
    center_xy = spatial.voxel_to_physical([10.5, 9.5, 10.0])[:2]
    assert np.mean(cl[:, 0]) == pytest.approx(center_xy[0], abs=2.0)
    assert np.mean(cl[:, 1]) == pytest.approx(center_xy[1], abs=2.5)


def test_branched_stone_sub_region_alias_does_not_fallback_to_primary_calyx():
    """Aliased secondary sub_regions must resolve against normalized calyx_results instead of falling back to primary."""
    graph = build_procedural_collecting_system_graph("CASE_BRANCH_ALIAS")
    sheath_tip = graph.nodes["APEX_LP"].position_lps_mm
    tract_dir = np.array([1.0, 0.0, 0.0])

    report = evaluate_trajectory_reachability(
        graph=graph,
        trajectory_id="TRAJ_BRANCH",
        entered_calyx_id="LP",
        sheath_tip_lps=sheath_tip,
        tract_unit_vector=tract_dir,
        instrument_model_id="BOSTON_SCI_LITHOVUE",
    )
    # Guarantee primary LP is reachable and secondary MP is unreachable
    report.calyx_results["LP"] = replace(
        report.calyx_results["LP"],
        is_reachable=True,
        is_rigid_reachable=True,
    )
    report.calyx_results["MP"] = replace(
        report.calyx_results["MP"],
        is_reachable=False,
        is_rigid_reachable=False,
    )

    branched_stone = StoneBurdenUnit(
        stone_id="S_BRANCHED",
        calyx_id="Lower Posterior Calyx",
        volume_mm3=200.0,
        max_caliper_mm=14.0,
        centroid_lps_mm=graph.nodes["APEX_LP"].position_lps_mm,
        sub_regions=[
            (graph.nodes["APEX_LP"].position_lps_mm, 80.0, "LOWER_POLE_POSTERIOR"),
            (graph.nodes["APEX_MP"].position_lps_mm, 120.0, "Middle Posterior Calyx"),
        ],
    )

    cov_map = evaluate_geometric_stone_coverage(
        reachability_report=report,
        stones=[branched_stone],
        graph=graph,
    )
    assert len(cov_map.stone_items) == 1
    item = cov_map.stone_items[0]
    assert item.accessible_volume_mm3 == pytest.approx(80.0, abs=1e-6)
    assert item.coverage_fraction == pytest.approx(0.4, abs=1e-6)
    assert item.access_mode == "PARTIAL"
    assert item.access_class == StoneAccessClass.FLEXIBLY_ACCESSIBLE
    assert "S_BRANCHED" in cov_map.partially_accessible_stone_ids
    assert "S_BRANCHED" not in cov_map.fully_accessible_stone_ids
