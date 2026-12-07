"""
Regression tests for voxel-to-physical coordinate fixes (T1 PR 1).

Volume axes everywhere are [row, col, slice]; physical space is LPS in mm.
"""

import numpy as np
import pytest

from acucalyx.geometry.coordinates import SpatialOrientation
from acucalyx.pipeline import segment_heuristic_anatomy
from acucalyx.anatomy.segmentation import OrganLabel
from acucalyx.anatomy.thoracic_risk import evaluate_thoracic_access_risk
from acucalyx.anatomy.backends import get_segmentation_backend, NnUNetBackend
from acucalyx.stones.candidate_detection import detect_stone_candidates, KIDNEY_SEARCH_MARGIN_MM


# ---------------------------------------------------------------------------
# segment_heuristic_anatomy: kidney selection must use the real affine
# ---------------------------------------------------------------------------

def _two_blob_volume(iop, origin, spacing=(1.0, 1.0, 2.0), shape=(90, 90, 40)):
    """Soft-tissue ellipsoids in air: the real kidney near the renal fossa and a decoy 25 mm above."""
    sp = SpatialOrientation.from_dicom_parameters(iop, origin, [spacing[0], spacing[1]], spacing[2])
    mid_z = float(sp.voxel_to_physical([(s - 1) / 2.0 for s in shape])[2])
    phys = sp.voxel_to_physical(np.indices(shape).reshape(3, -1).T).reshape(*shape, 3)
    vol = np.full(shape, -1000.0, dtype=np.float32)
    blobs = {}
    for name, centre in (("kidney", (20.0, 10.0, mid_z)), ("decoy", (22.0, 12.0, mid_z + 25.0))):
        blob = np.linalg.norm((phys - np.array(centre)) / 8.0, axis=-1) <= 1.0
        assert blob.any(), f"{name} blob fell outside the test volume"
        blobs[name] = blob
        vol[blob] = 40.0
    return sp, vol, blobs


@pytest.mark.parametrize(
    "iop, origin",
    [
        ([1, 0, 0, 0, 1, 0], [-45.0, -45.0, 0.0]),        # axis-aligned, origin z = 0
        ([1, 0, 0, 0, 1, 0], [-45.0, -45.0, -300.0]),     # axis-aligned, large negative origin z
        ([-1, 0, 0, 0, -1, 0], [45.0, 45.0, -30.0]),      # rotated 180 deg (flipped x / y)
    ],
    ids=["origin_z0", "origin_z_minus300", "flipped_xy"],
)
def test_heuristic_kidney_selected_in_physical_frame(iop, origin):
    sp, vol, blobs = _two_blob_volume(iop, origin)
    masks = segment_heuristic_anatomy(vol, sp, target_side="left")
    kidney = masks.get_mask(OrganLabel.KIDNEY_LEFT)

    assert kidney.sum() > 0
    assert (kidney & blobs["kidney"]).sum() == kidney.sum(), "wrong component chosen as kidney"
    assert (kidney & blobs["decoy"]).sum() == 0


# ---------------------------------------------------------------------------
# thoracic risk: rib level must be compared in the LPS frame of the trajectory
# ---------------------------------------------------------------------------

def _thoracic_fixture(traj_z):
    shape = (40, 40, 30)
    sp = SpatialOrientation.from_dicom_parameters(
        [1, 0, 0, 0, 1, 0], [-20.0, -20.0, -300.0], [1.0, 1.0], 2.0
    )
    rib_11 = np.zeros(shape, bool)
    rib_11[10:30, 10:30, 10:13] = True               # top slice k=12 -> z = -300 + 2*12 = -276 mm
    lung = np.zeros(shape, bool)
    lung[15:20, 15:20, 25:29] = True                  # present so the lung check is "assessable"
    traj = np.array([[0.0, 0.0, traj_z - 6.0], [0.0, 0.0, traj_z]])
    return evaluate_thoracic_access_risk(traj, lung, rib_11, None, sp)


def test_thoracic_trajectory_above_rib_11_is_supracostal_with_nonzero_origin():
    # rib 11 top is at -276 mm; a trajectory reaching -270 mm passes above it
    res = _thoracic_fixture(traj_z=-270.0)
    assert res.supracostal_level == "SUPRACOSTAL_11"
    assert res.crosses_diaphragm is True


def test_thoracic_trajectory_below_rib_11_is_subcostal_with_nonzero_origin():
    res = _thoracic_fixture(traj_z=-285.0)
    assert res.supracostal_level == "SUBCOSTAL"
    assert res.crosses_diaphragm is False


# ---------------------------------------------------------------------------
# stone search margin must be a physical distance, not a voxel count
# ---------------------------------------------------------------------------

def _stone_volume_with_blob_at(offset_voxels, axis):
    """Coarse Z (5 mm) / fine in-plane (0.7 mm) volume with a dense blob `offset_voxels` from the kidney."""
    shape = (60, 60, 30)
    sp = SpatialOrientation.from_dicom_parameters([1, 0, 0, 0, 1, 0], [0.0, 0.0, 0.0], [0.7, 0.7], 5.0)
    vol = np.full(shape, 40.0, dtype=np.float32)
    kidney = np.zeros(shape, bool)
    kidney[25:35, 25:35, 14:16] = True
    centre = [29, 29, 14]
    centre[axis] = (35 if axis < 2 else 16) + offset_voxels   # beyond the kidney edge along `axis`
    blob = np.zeros(shape, bool)
    blob[centre[0]:centre[0] + 2, centre[1]:centre[1] + 2, centre[2]:centre[2] + 1] = True
    vol[blob] = 900.0
    return sp, vol, kidney


def test_stone_search_margin_is_not_over_dilated_along_coarse_z():
    # Blob two 5 mm slices (>= 10 mm) above the kidney: outside the 5 mm margin.
    # The old voxel-count dilation (7 iterations in every axis) swept 35 mm in Z and kept it.
    sp, vol, kidney = _stone_volume_with_blob_at(offset_voxels=2, axis=2)
    assert KIDNEY_SEARCH_MARGIN_MM == 5.0
    assert detect_stone_candidates(vol, sp, kidney_mask=kidney, min_volume_voxels=1) == []


def test_stone_search_margin_still_catches_stone_within_5mm():
    # In-plane the blob starts 3 voxels * 0.7 mm = 2.1 mm from the kidney edge: inside the margin
    sp, vol, kidney = _stone_volume_with_blob_at(offset_voxels=3, axis=0)
    found = detect_stone_candidates(vol, sp, kidney_mask=kidney, min_volume_voxels=1)
    assert len(found) == 1


# ---------------------------------------------------------------------------
# backend factory spelling
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("name", ["nnunet", "nnUNet", "nnumet"])
def test_nnunet_backend_factory_accepts_correct_and_legacy_spelling(name):
    assert isinstance(get_segmentation_backend(name, model_folder="models/renal"), NnUNetBackend)
