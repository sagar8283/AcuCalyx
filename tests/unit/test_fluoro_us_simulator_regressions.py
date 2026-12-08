"""
Regression tests for fluoroscopy & ultrasound simulators (T1 PR 7):
- Motion projection envelope scaling (2 * sigma in px, 1.0 px floor)
- Rehearsal simulator phase progression (0.0, 0.5, 0.9, 0.99, 1.0 + stone_centroids)
- Ultrasound B-mode distal enhancement behind fluid calyx, stone shadow cone,
  and bone vs. calculus separation under overlapping HU.
"""

from dataclasses import replace
import math
import numpy as np
import pytest

from acucalyx.fluoroscopy.carm_profile import PHILIPS_ZENITION_70
from acucalyx.fluoroscopy.motion_projection import compute_projected_motion_envelope
from acucalyx.fluoroscopy.rehearsal_simulator import (
    AnatomicalProgressionPhase,
    PunctureRehearsalSimulator,
    TargetFornicealZone,
)
from acucalyx.fluoroscopy.surgical_pose import build_carm_projection_geometry
from acucalyx.geometry.coordinates import SpatialOrientation
from acucalyx.geometry.transforms import LineSegment3D
from acucalyx.ultrasound.bmode_simulator import BModeUltrasoundSimulator
from acucalyx.ultrasound.probe_profile import CURVILINEAR_C5_2, UltrasoundProbePose


def test_motion_envelope_orthographic_like_pose_scales_once_and_respects_floor():
    # Large SID & SOD=SID (magnification = 1.0, orthographic-like) with beam along +Y (AP)
    ortho_profile = replace(
        PHILIPS_ZENITION_70,
        source_to_detector_distance_mm=100000.0,
        source_to_isocenter_distance_mm=100000.0,
    )
    target = np.array([0.0, 0.0, 0.0])
    pose = build_carm_projection_geometry(
        beam_direction_lps=np.array([0.0, 1.0, 0.0]),
        target_isocenter_lps=target,
        profile=ortho_profile,
    )
    out_res = (ortho_profile.detector_width_px, ortho_profile.detector_height_px)
    px_pitch_mm = ortho_profile.pixel_pitch_mm[0]

    cc_sigma_mm = 6.0
    ml_sigma_mm = 3.0
    env = compute_projected_motion_envelope(
        target_lps_mm=target,
        pose=pose,
        output_resolution=out_res,
        craniocaudal_sigma_mm=cc_sigma_mm,
        anteroposterior_sigma_mm=2.0,
        mediolateral_sigma_mm=ml_sigma_mm,
        confidence_factor=2.0,
    )
    expected_major_px = 2.0 * (cc_sigma_mm / px_pitch_mm)
    expected_minor_px = 2.0 * (ml_sigma_mm / px_pitch_mm)

    assert env.semi_major_axis_px == pytest.approx(expected_major_px, rel=1e-2)
    assert env.semi_minor_axis_px == pytest.approx(expected_minor_px, rel=1e-2)

    # Tiny sigma must hit the 1.0 px floor
    env_tiny = compute_projected_motion_envelope(
        target_lps_mm=target,
        pose=pose,
        output_resolution=out_res,
        craniocaudal_sigma_mm=0.01,
        anteroposterior_sigma_mm=0.01,
        mediolateral_sigma_mm=0.01,
        confidence_factor=2.0,
    )
    assert env_tiny.semi_major_axis_px == pytest.approx(1.0)
    assert env_tiny.semi_minor_axis_px == pytest.approx(1.0)


def test_rehearsal_phases_all_milestones_and_stone_centroid_gating():
    sim = PunctureRehearsalSimulator(carm_profile=PHILIPS_ZENITION_70)
    start_pt = np.array([20.0, 30.0, 30.0])
    end_pt = np.array([20.0, 40.0, 30.0])  # 10 mm trajectory -> 0.90 is 1.0 mm before apex (inside target zone)
    traj = LineSegment3D(start_point=start_pt, end_point=end_pt)
    zone = TargetFornicealZone(
        calyx_name="lower_pole_posterior",
        forniceal_apex_lps=end_pt,
        infundibular_axis_unit=np.array([0.0, 1.0, 0.0]),
    )
    spatial = SpatialOrientation.from_dicom_parameters(
        image_orientation_patient=[1.0, 0.0, 0.0, 0.0, 1.0, 0.0],
        image_position_patient=[0.0, -100.0, 0.0],
        pixel_spacing=[1.0, 1.0],
        slice_spacing=1.0,
    )

    assert sim.compute_advancement_state(traj, zone, 0.0, spatial).active_progression_phase == AnatomicalProgressionPhase.SKIN_ENTRY
    assert sim.compute_advancement_state(traj, zone, 0.5, spatial).active_progression_phase == AnatomicalProgressionPhase.PARENCHYMAL_TUNNEL
    assert sim.compute_advancement_state(traj, zone, 0.9, spatial).active_progression_phase == AnatomicalProgressionPhase.PAPILLARY_TARGET_ZONE
    assert sim.compute_advancement_state(traj, zone, 0.99, spatial).active_progression_phase == AnatomicalProgressionPhase.CALCULUS_CONTACT
    assert sim.compute_advancement_state(traj, zone, 1.0, spatial).active_progression_phase == AnatomicalProgressionPhase.CALCULUS_CONTACT

    # Stone centroids gating: within contact_radius_mm -> CALCULUS_CONTACT; far or empty -> PAPILLARY_TARGET_ZONE
    near_stone = [end_pt + np.array([2.0, 0.0, 0.0])]
    far_stone = [end_pt + np.array([20.0, 0.0, 0.0])]
    assert sim.compute_advancement_state(
        traj, zone, 0.99, spatial, stone_centroids=near_stone, contact_radius_mm=5.0
    ).active_progression_phase == AnatomicalProgressionPhase.CALCULUS_CONTACT
    assert sim.compute_advancement_state(
        traj, zone, 0.99, spatial, stone_centroids=far_stone, contact_radius_mm=5.0
    ).active_progression_phase == AnatomicalProgressionPhase.PAPILLARY_TARGET_ZONE
    assert sim.compute_advancement_state(
        traj, zone, 1.0, spatial, stone_centroids=[], contact_radius_mm=5.0
    ).active_progression_phase == AnatomicalProgressionPhase.PAPILLARY_TARGET_ZONE

    # Outside target zone at 0.90 -> COLLECTING_SYSTEM_LUMEN
    far_zone = TargetFornicealZone(
        calyx_name="distant",
        forniceal_apex_lps=end_pt + np.array([50.0, 0.0, 0.0]),
        infundibular_axis_unit=np.array([0.0, 1.0, 0.0]),
    )
    assert sim.compute_advancement_state(
        traj, far_zone, 0.9, spatial
    ).active_progression_phase == AnatomicalProgressionPhase.COLLECTING_SYSTEM_LUMEN


def test_ultrasound_distal_enhancement_behind_fluid_calyx_and_stone_shadow():
    sim = BModeUltrasoundSimulator(probe=CURVILINEAR_C5_2, random_seed=42)
    res = sim.simulate_synthetic_phantom(has_stone=True, has_needle=False, stone_depth_mm=65.0)
    img = res.image_uint8
    n_depths, n_lines = img.shape
    max_depth = CURVILINEAR_C5_2.max_imaging_depth_mm
    stone_r = int(round((65.0 / max_depth) * n_depths))
    stone_c = n_lines // 2

    # Calyx lumen interior (above stone, inside calyx radius < 10) must stay dark
    calyx_interior = img[stone_r - 16 : stone_r - 10, stone_c - 3 : stone_c + 4]
    assert float(np.mean(calyx_interior)) < 45.0

    # Distal enhancement posterior to fluid calyx (r > stone_r, flanking the stone) vs lateral parenchyma
    distal_r_end = min(n_depths, int(round((115.0 / max_depth) * n_depths)))
    flanking_enhanced = np.concatenate([
        img[stone_r + 3 : distal_r_end, stone_c - 9 : stone_c - 7].ravel(),
        img[stone_r + 3 : distal_r_end, stone_c + 8 : stone_c + 10].ravel(),
    ])
    lateral_parenchyma = img[stone_r + 3 : distal_r_end, stone_c + 18 : stone_c + 26]
    assert float(np.mean(flanking_enhanced)) > float(np.mean(lateral_parenchyma)) + 10.0

    # Posterior acoustic shadow cone directly behind stone (r > stone_r) must be dark
    stone_shadow = img[stone_r + 8 : distal_r_end, stone_c - 4 : stone_c + 5]
    assert float(np.mean(stone_shadow)) < 35.0
    assert float(np.mean(stone_shadow)) < float(np.mean(lateral_parenchyma)) - 40.0


def test_ultrasound_bone_and_calculus_separated_under_overlapping_hu():
    sim_bone = BModeUltrasoundSimulator(probe=CURVILINEAR_C5_2, random_seed=42)
    sim_calc = BModeUltrasoundSimulator(probe=CURVILINEAR_C5_2, random_seed=42)

    # 3D CT volume [Z, Y, X] with soft tissue (38 HU) and an overlapping 900 HU target
    ct = np.full((60, 60, 60), 38.0, dtype=np.float32)
    target_mask = np.zeros_like(ct, dtype=bool)
    target_mask[25:35, 22:28, 25:35] = True
    ct[target_mask] = 900.0

    pose = UltrasoundProbePose(
        origin=np.array([30.0, 0.0, 30.0]),
        axial_direction=np.array([0.0, 1.0, 0.0]),
        lateral_direction=np.array([1.0, 0.0, 0.0]),
        elevational_direction=np.array([0.0, 0.0, 1.0]),
    )

    res_bone = sim_bone.simulate_from_ct_volume(
        ct_volume=ct,
        voxel_spacing_mm=(1.0, 1.0, 1.0),
        volume_origin_mm=(0.0, 0.0, 0.0),
        probe_pose=pose,
        bone_mask=target_mask,
    )
    res_calc = sim_calc.simulate_from_ct_volume(
        ct_volume=ct,
        voxel_spacing_mm=(1.0, 1.0, 1.0),
        volume_origin_mm=(0.0, 0.0, 0.0),
        probe_pose=pose,
        calculus_mask=target_mask,
    )

    # Cortical bone (6.5 dB/cm/MHz) and calcium oxalate calculus (15.0 dB/cm/MHz) must produce distinct images
    assert not np.array_equal(res_bone.image_uint8, res_calc.image_uint8)
    assert res_bone.mean_echogenicity > res_calc.mean_echogenicity
