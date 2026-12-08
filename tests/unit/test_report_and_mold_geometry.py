"""
Regression tests for mold affine geometry, keyframe slice orientation/anisotropic scaling,
and report hazard clearance extraction & rendering (T1 PR 9).
"""

import math
import numpy as np
import pytest
import trimesh
from reportlab.graphics.shapes import String

from acucalyx.audit.provenance import create_provenance_record
from acucalyx.collecting_system.visibility_gate import PCSVisibilityResult, PCSVisibilityState
from acucalyx.geometry.coordinates import SpatialOrientation
from acucalyx.geometry.distance_fields import HazardClearanceResult
from acucalyx.ingestion.quality_gate import QualityGateResult
from acucalyx.phantom.mold_generator import PhantomMoldCADGenerator
from acucalyx.planning.pareto_optimizer import CandidateTrajectory
from acucalyx.reports.figures import create_clearance_summary_bar_drawing
from acucalyx.reports.keyframe_renderer import (
    _anisotropic_corridor_offset_px,
    render_axial_mpr_keyframe,
    render_coronal_mpr_keyframe,
)
from acucalyx.reports.planning_report import (
    extract_candidate_clearance_summary,
    generate_preoperative_planning_pdf,
)
from acucalyx.stones.attenuation import StoneAttenuationProfile
from acucalyx.stones.volumetry import StoneMorphometry


def _make_hazard(name: str, eff_mm: float, intersecting: bool = False) -> HazardClearanceResult:
    return HazardClearanceResult(
        hazard_name=name,
        observed_clearance_mm=eff_mm + 2.0,
        effective_clearance_mm=eff_mm,
        is_intersecting=intersecting,
        closest_path_point=np.array([0.0, 0.0, 0.0]),
        closest_hazard_point=np.array([eff_mm + 2.0, 0.0, 0.0]),
        total_uncertainty_mm=2.0,
        confidence_level="HIGH",
    )


def _make_candidate(hazards, min_eff: float, rib_cls: str = "SUBCOSTAL") -> CandidateTrajectory:
    return CandidateTrajectory(
        candidate_id="CAND_001",
        target_calyx_name="LOWER_POLE_POSTERIOR",
        entry_point_lps=np.array([40.0, 20.0, 10.0]),
        target_point_lps=np.array([10.0, 5.0, 10.0]),
        tract_length_mm=33.5,
        min_effective_clearance_mm=min_eff,
        hazard_evaluations=hazards,
        reachable_stone_fraction=0.95,
        required_scope_deflection_deg=12.0,
        access_rib_classification=rib_cls,
        is_pareto_optimal=True,
    )


def test_mold_extract_surface_mesh_honors_full_affine_and_winding():
    # Rotated 30-deg IOP, anisotropic spacing [1.5, 1.0, 2.5], non-zero origin, det < 0
    theta = math.radians(30.0)
    x_dir = [math.cos(theta), math.sin(theta), 0.0]
    y_dir = [-math.sin(theta), math.cos(theta), 0.0]
    spatial = SpatialOrientation.from_dicom_parameters(
        image_orientation_patient=x_dir + y_dir,
        image_position_patient=[-20.0, 15.0, -30.0],
        pixel_spacing=[1.5, 1.0],
        slice_spacing=2.5,
    )
    assert float(np.linalg.det(spatial.affine_matrix[:3, :3])) < 0.0

    # Off-center box in [row, col, slice]
    mask = np.zeros((24, 24, 20), dtype=bool)
    mask[6:12, 12:18, 5:11] = True

    gen = PhantomMoldCADGenerator()
    verts_lps, faces = gen.extract_surface_mesh(mask, spatial)

    # Expected physical centroid from spatial.voxel_to_physical([8.5, 14.5, 7.5])
    expected_center = spatial.voxel_to_physical([8.5, 14.5, 7.5])
    mesh_center = np.mean(verts_lps, axis=0)
    np.testing.assert_allclose(mesh_center, expected_center, atol=0.5)

    # Face winding sign must match a positive-determinant affine (outward winding preserved)
    spatial_pos = SpatialOrientation.from_dicom_parameters(
        image_orientation_patient=x_dir + y_dir,
        image_position_patient=[-20.0, 15.0, -30.0],
        pixel_spacing=[1.5, 1.0],
        slice_spacing=2.5,
        slice_direction=-np.cross(x_dir, y_dir),
    )
    assert float(np.linalg.det(spatial_pos.affine_matrix[:3, :3])) > 0.0
    verts_pos, faces_pos = gen.extract_surface_mesh(mask, spatial_pos)

    def _signed_vol(v, f):
        return float(np.sum(np.einsum("ij,ij->i", v[f[:, 0]], np.cross(v[f[:, 1]], v[f[:, 2]]))) / 6.0)

    sv_neg = _signed_vol(verts_lps, faces)
    sv_pos = _signed_vol(verts_pos, faces_pos)
    assert sv_neg > 0.0
    assert sv_pos > 0.0
    assert sv_neg == pytest.approx(sv_pos, rel=1e-6)
    assert trimesh.Trimesh(vertices=verts_lps, faces=faces, process=False).is_volume
    assert trimesh.Trimesh(vertices=verts_pos, faces=faces_pos, process=False).is_volume


def test_keyframe_renderer_flipped_z_and_anisotropic_corridor_margin():
    # Slice direction -Z (slice 0 is Superior +Z, slice N-1 is Inferior -Z) and dz = 4.0 mm
    spatial = SpatialOrientation.from_dicom_parameters(
        image_orientation_patient=[1.0, 0.0, 0.0, 0.0, 1.0, 0.0],
        image_position_patient=[-16.0, -16.0, 40.0],
        pixel_spacing=[1.0, 1.0],
        slice_spacing=4.0,
        slice_direction=[0.0, 0.0, -1.0],
    )
    vol = np.full((32, 32, 20), -100.0, dtype=np.float32)
    # Place target in Superior half (Z = +32 mm -> slice k = 2)
    target_lps = np.array([0.0, 0.0, 32.0])
    entry_lps = np.array([10.0, 0.0, 32.0])
    v_t = spatial.physical_to_voxel(target_lps)
    vol[int(round(v_t[0])) - 1 : int(round(v_t[0])) + 2, int(round(v_t[1])) - 1 : int(round(v_t[1])) + 2, 2] = 1200.0

    img_ax = render_axial_mpr_keyframe(vol, spatial, entry_lps, target_lps, image_size=(256, 256))
    img_cor = render_coronal_mpr_keyframe(vol, spatial, entry_lps, target_lps, image_size=(256, 256))
    assert img_ax.size == (256, 256)
    assert img_cor.size == (256, 256)

    # In coronal view, Superior (+Z, k=2) must be in the TOP half (y < 128) where the green reticle is drawn
    arr_cor = np.array(img_cor)
    green_mask = (arr_cor[:, :, 1] > 150) & (arr_cor[:, :, 0] < 50)
    ys, _ = np.where(green_mask)
    assert len(ys) > 0
    assert float(np.mean(ys)) < 128.0

    # Anisotropic corridor offset for horizontal trajectory (along X): perpendicular is Z (dz = 4.0 mm)
    ox, oy = _anisotropic_corridor_offset_px(
        ex_px=200.0, ey_px=100.0, tx_px=100.0, ty_px=100.0,
        margin_mm=8.0,
        px_per_mm_x=256.0 / 32.0,  # 8 px/mm
        px_per_mm_y=256.0 / (20 * 4.0),  # 3.2 px/mm
    )
    assert abs(ox) < 1e-6
    assert abs(oy) == pytest.approx(8.0 * 3.2, rel=1e-3)


def test_report_hazard_clearance_summary_and_all_hazards_rendered(tmp_path):
    hazards = [
        _make_hazard("colon", 18.5),
        _make_hazard("pleural_recess", 0.0, intersecting=True),
        _make_hazard("rib_bone", 7.0),
        _make_hazard("liver", 2.0),
        _make_hazard("spleen", 12.0),
        _make_hazard("intercostal_nv_bundle", 5.5),
    ]
    cand = _make_candidate(hazards, min_eff=0.0, rib_cls="SUBCOSTAL")
    summary = extract_candidate_clearance_summary(cand)

    # Must report colon's 18.5 mm, NOT min_effective_clearance_mm (0.0 mm)
    assert summary["colon_clearance_mm"] == pytest.approx(18.5)
    assert summary["colon_clearance_text"] == "18.5mm (eff)"
    # Pleural risk must reflect intersecting pleural_recess even on SUBCOSTAL approach
    assert summary["pleural_at_risk"] is True
    assert set(summary["hazards_by_name"].keys()) == {
        "colon", "pleural_recess", "rib_bone", "liver", "spleen", "intercostal_nv_bundle"
    }

    # Missing colon in non-empty evaluations -> "N/E"
    cand_no_colon = _make_candidate([_make_hazard("liver", 4.0)], min_eff=4.0)
    assert extract_candidate_clearance_summary(cand_no_colon)["colon_clearance_text"] == "N/E"

    # Empty evaluations -> legacy fallback to min_effective_clearance_mm
    cand_empty = _make_candidate([], min_eff=14.2)
    assert extract_candidate_clearance_summary(cand_empty)["colon_clearance_text"] == "14.2mm (eff)"

    # SUPRACOSTAL_10 must also flag pleural_at_risk even without an intersecting pleural_recess eval
    cand_supra10 = _make_candidate([_make_hazard("pleural_recess", 12.0)], min_eff=12.0, rib_cls="SUPRACOSTAL_10")
    assert extract_candidate_clearance_summary(cand_supra10)["pleural_at_risk"] is True

    # Figure must render all 6 hazards (no [:3] truncation)
    drawing = create_clearance_summary_bar_drawing(cand)
    strings = [c.text for c in drawing.contents if isinstance(c, String)]
    for expected in ("COLON", "PLEURAL_RECESS", "RIB_BONE", "LIVER", "SPLEEN", "INTERCOSTAL_NV_BUNDL"):
        assert any(expected in s for s in strings), f"Missing {expected} in {strings}"

    # PDF generation succeeds with all 6 hazards
    pdf_path = generate_preoperative_planning_pdf(
        output_path=tmp_path / "report.pdf",
        provenance=create_provenance_record("CASE_R9", "S1", "SER1", input_data_hash="a" * 64),
        quality_gate=QualityGateResult(True, [], [], 1.0, 1.0, "HIGH", 1.0, (1.0, 1.0), 1.0, False, "STD"),
        pcs_visibility=PCSVisibilityResult(PCSVisibilityState.DIRECTLY_OPACIFIED, 0.9, 1000.0, 120.0, True, "OK"),
        stones=[StoneMorphometry(1, 200.0, 200, np.zeros(3), 8.0, np.ones(3), "DENSE")],
        attenuations=[StoneAttenuationProfile(1, 900.0, 900.0, 1100.0, 50.0, 700.0, 0.0, 0.5, 0.5, "N/A")],
        candidates=[cand],
    )
    assert pdf_path.is_file() and pdf_path.stat().st_size > 2000
