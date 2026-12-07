"""Unit tests for AcuCalyx DICOM PS 3.15 Annex E PHIGuard hardening."""

from __future__ import annotations

import copy
from pathlib import Path

import numpy as np
import pydicom
import pytest
from pydicom.dataset import Dataset
from pydicom.sequence import Sequence
from pydicom.tag import Tag
from pydicom.uid import generate_uid

from acucalyx.cybersecurity.phi_guard import (
    PHIGuard,
    PHIGuardError,
    _PSEUDO_UID_ROOT,
)
from acucalyx.ingestion.dicom import load_dicom_series
from tests.unit.test_dicom_ingestion import create_synthetic_dicom_slice

TEST_KEY_A = b"UNIT_TEST_HMAC_KEY_ALPHA_32BYTES!"
TEST_KEY_B = b"UNIT_TEST_HMAC_KEY_BRAVO_32BYTES!"


def _base_spatial_dataset() -> Dataset:
    ds = Dataset()
    ds.Modality = "CT"
    ds.Rows = 64
    ds.Columns = 64
    ds.BitsAllocated = 16
    ds.BitsStored = 16
    ds.HighBit = 15
    ds.PixelRepresentation = 1
    ds.PhotometricInterpretation = "MONOCHROME2"
    ds.PixelSpacing = [0.75, 0.75]
    ds.SliceThickness = 1.25
    ds.ImagePositionPatient = [-120.0, -90.0, 45.0]
    ds.ImageOrientationPatient = [1.0, 0.0, 0.0, 0.0, 1.0, 0.0]
    ds.RescaleIntercept = -1024.0
    ds.RescaleSlope = 1.0
    ds.InstanceNumber = 1
    return ds


@pytest.mark.parametrize(
    "tag,vr,value",
    [
        ((0x0008, 0x0020), "DA", "20261201"),
        ((0x0008, 0x0021), "DA", "20261201"),
        ((0x0008, 0x0022), "DA", "20261201"),
        ((0x0008, 0x0023), "DA", "20261201"),
        ((0x0008, 0x002A), "DT", "20261201103000.000"),
        ((0x0008, 0x0030), "TM", "103000"),
        ((0x0008, 0x0031), "TM", "103005"),
        ((0x0008, 0x0032), "TM", "103010"),
        ((0x0008, 0x0033), "TM", "103015"),
        ((0x0010, 0x0030), "DA", "19800101"),
        ((0x0010, 0x0040), "CS", "F"),
        ((0x0010, 0x1010), "AS", "046Y"),
    ],
)
def test_z_action_tags_zeroed(tag, vr, value) -> None:
    ds = _base_spatial_dataset()
    ds.add_new(tag, vr, value)

    guard = PHIGuard(hmac_key=TEST_KEY_A)
    scrubbed = guard.deidentify(ds)

    assert tag in scrubbed
    assert scrubbed[tag].value == ""
    compliant, violations = guard.verify_compliance(scrubbed)
    assert compliant, violations


@pytest.mark.parametrize(
    "tag,vr,value",
    [
        ((0x0010, 0x1000), "LO", "ALT-MRN-99"),
        ((0x0010, 0x1001), "PN", "DOE^JANE"),
        ((0x0010, 0x1005), "PN", "SMITH^JANE"),
        ((0x0010, 0x1040), "LO", "123 Main St"),
        ((0x0010, 0x1060), "PN", "SMITH^MARY"),
        ((0x0010, 0x21B0), "LT", "History of nephrolithiasis"),
        ((0x0010, 0x4000), "LT", "Sensitive patient note"),
        ((0x0008, 0x0080), "LO", "Metro General Hospital"),
        ((0x0008, 0x0081), "ST", "456 Hospital Way"),
        ((0x0008, 0x0090), "PN", "DR^REFERRING"),
        ((0x0008, 0x1010), "SH", "CT-SCANNER-04"),
        ((0x0008, 0x1030), "LO", "CT ABDOMEN PELVIS"),
        ((0x0008, 0x103E), "LO", "RENAL STONE PROTOCOL"),
        ((0x0008, 0x1040), "LO", "Radiology"),
        ((0x0008, 0x1048), "PN", "DR^RECORD"),
        ((0x0008, 0x1050), "PN", "DR^PERFORMING"),
        ((0x0008, 0x1070), "PN", "TECH^JONES"),
        ((0x0018, 0x1000), "LO", "SN-99887766"),
        ((0x0020, 0x4000), "LT", "Left flank marker"),
        ((0x0032, 0x1032), "PN", "DR^REQUESTING"),
    ],
)
def test_x_action_tags_removed(tag, vr, value) -> None:
    ds = _base_spatial_dataset()
    ds.add_new(tag, vr, value)

    guard = PHIGuard(hmac_key=TEST_KEY_A)
    scrubbed = guard.deidentify(ds)

    assert tag not in scrubbed
    compliant, violations = guard.verify_compliance(scrubbed)
    assert compliant, violations


@pytest.mark.parametrize(
    "private_tag",
    [
        (0x0009, 0x0010),
        (0x0011, 0x1023),
        (0x0029, 0x1010),
    ],
)
def test_private_tags_removed(private_tag) -> None:
    ds = _base_spatial_dataset()
    ds.add_new(private_tag, "LO", "VENDOR_SECRET_BLOB")

    guard = PHIGuard(hmac_key=TEST_KEY_A)
    scrubbed = guard.deidentify(ds)

    assert private_tag not in scrubbed
    compliant, violations = guard.verify_compliance(scrubbed)
    assert compliant, violations


def test_d_and_u_actions_including_frame_of_reference_uid() -> None:
    ds = _base_spatial_dataset()
    ds.PatientName = "DOE^JOHN"
    ds.PatientID = "MRN-554433"
    ds.AccessionNumber = "ACC-998877"
    ds.StudyInstanceUID = "1.2.3.4.5.100"
    ds.SeriesInstanceUID = "1.2.3.4.5.200"
    ds.SOPInstanceUID = "1.2.3.4.5.300"
    ds.FrameOfReferenceUID = "1.2.3.4.5.400"

    guard = PHIGuard(hmac_key=TEST_KEY_A)
    scrubbed = guard.deidentify(ds)

    assert scrubbed.PatientName == "ANONYMIZED^PCNL"
    assert scrubbed.PatientID.startswith("ACU-")
    assert scrubbed.AccessionNumber.startswith("ACC-")
    for kw in ("StudyInstanceUID", "SeriesInstanceUID", "SOPInstanceUID", "FrameOfReferenceUID"):
        val = str(getattr(scrubbed, kw))
        assert val.startswith(f"{_PSEUDO_UID_ROOT}.")
        assert val != getattr(_base_spatial_dataset(), kw, None)
    assert scrubbed.FrameOfReferenceUID != "1.2.3.4.5.400"

    compliant, violations = guard.verify_compliance(scrubbed)
    assert compliant, violations


def test_nested_sequences_scrubbed_while_enhanced_geometry_survives() -> None:
    ds = _base_spatial_dataset()

    # Enhanced multi-frame CT geometry inside Shared/PerFrameFunctionalGroupsSequence
    pixel_measures = Dataset()
    pixel_measures.PixelSpacing = [0.625, 0.625]
    pixel_measures.SliceThickness = 1.0

    shared_item = Dataset()
    shared_item.PixelMeasuresSequence = Sequence([pixel_measures])
    shared_item.InstitutionName = "Shared Secret Clinic"
    ds.SharedFunctionalGroupsSequence = Sequence([shared_item])

    plane_pos = Dataset()
    plane_pos.ImagePositionPatient = [-110.0, -85.0, 22.5]
    plane_ori = Dataset()
    plane_ori.ImageOrientationPatient = [1.0, 0.0, 0.0, 0.0, 1.0, 0.0]

    per_frame_item = Dataset()
    per_frame_item.PlanePositionSequence = Sequence([plane_pos])
    per_frame_item.PlaneOrientationSequence = Sequence([plane_ori])
    per_frame_item.StudyDate = "20261201"
    per_frame_item.PatientComments = "Nested PHI comment"
    per_frame_item.add_new((0x0013, 0x1010), "LO", "Nested Private Tag")
    ds.PerFrameFunctionalGroupsSequence = Sequence([per_frame_item])

    guard = PHIGuard(hmac_key=TEST_KEY_A)
    scrubbed = guard.deidentify(ds)

    # Nested PHI and private tags scrubbed
    s_item = scrubbed.SharedFunctionalGroupsSequence[0]
    assert (0x0008, 0x0080) not in s_item
    pf_item = scrubbed.PerFrameFunctionalGroupsSequence[0]
    assert pf_item.StudyDate == ""
    assert (0x0010, 0x4000) not in pf_item
    assert (0x0013, 0x1010) not in pf_item

    # Nested geometry preserved intact
    pm = s_item.PixelMeasuresSequence[0]
    assert [float(x) for x in pm.PixelSpacing] == [0.625, 0.625]
    assert float(pm.SliceThickness) == 1.0
    assert [float(x) for x in pf_item.PlanePositionSequence[0].ImagePositionPatient] == [-110.0, -85.0, 22.5]
    assert [float(x) for x in pf_item.PlaneOrientationSequence[0].ImageOrientationPatient] == [
        1.0, 0.0, 0.0, 0.0, 1.0, 0.0
    ]

    compliant, violations = guard.verify_compliance(scrubbed)
    assert compliant, violations


def test_determinism_and_key_isolation() -> None:
    ds1 = _base_spatial_dataset()
    ds1.PatientID = "MRN-777"
    ds1.FrameOfReferenceUID = "1.2.840.113619.2.55.3"
    ds1.SeriesInstanceUID = "1.2.840.113619.2.55.9"

    ds2 = copy.deepcopy(ds1)
    ds3 = copy.deepcopy(ds1)

    guard_a1 = PHIGuard(hmac_key=TEST_KEY_A)
    guard_a2 = PHIGuard(hmac_key=TEST_KEY_A)
    guard_b = PHIGuard(hmac_key=TEST_KEY_B)

    out_a1 = guard_a1.deidentify(ds1)
    out_a2 = guard_a2.deidentify(ds2)
    out_b = guard_b.deidentify(ds3)

    assert out_a1.PatientID == out_a2.PatientID
    assert out_a1.FrameOfReferenceUID == out_a2.FrameOfReferenceUID
    assert out_a1.SeriesInstanceUID == out_a2.SeriesInstanceUID

    assert out_a1.PatientID != out_b.PatientID
    assert out_a1.FrameOfReferenceUID != out_b.FrameOfReferenceUID
    assert out_a1.SeriesInstanceUID != out_b.SeriesInstanceUID


def test_deidentify_is_idempotent_and_rejects_malformed_root_uid() -> None:
    ds = _base_spatial_dataset()
    ds.PatientName = "SMITH^ALICE"
    ds.PatientID = "MRN-102030"
    ds.AccessionNumber = "ACC-1122"
    ds.StudyInstanceUID = "1.2.3.4.5"
    ds.SeriesInstanceUID = "1.2.3.4.6"
    ds.SOPInstanceUID = "1.2.3.4.7"
    ds.FrameOfReferenceUID = "1.2.3.4.8"

    guard = PHIGuard(hmac_key=TEST_KEY_A)
    once = guard.deidentify(ds)
    snapshot = copy.deepcopy(once)
    twice = guard.deidentify(once)

    assert twice.PatientName == snapshot.PatientName
    assert twice.PatientID == snapshot.PatientID
    assert twice.AccessionNumber == snapshot.AccessionNumber
    assert twice.StudyInstanceUID == snapshot.StudyInstanceUID
    assert twice.SeriesInstanceUID == snapshot.SeriesInstanceUID
    assert twice.SOPInstanceUID == snapshot.SOPInstanceUID
    assert twice.FrameOfReferenceUID == snapshot.FrameOfReferenceUID

    # Malformed UID starting with root but non-digit suffix must still be scrubbed
    malformed_uid = f"{_PSEUDO_UID_ROOT}.not-a-valid-suffix"
    assert guard.pseudonymizer.pseudonymize_uid(malformed_uid) != malformed_uid


def test_load_dicom_series_succeeds_after_deidentify(tmp_path: Path) -> None:
    study_uid = generate_uid()
    series_uid = generate_uid()
    for_uid = generate_uid()
    guard = PHIGuard(hmac_key=TEST_KEY_A)

    dicom_dir = tmp_path / "scrubbed_series"
    dicom_dir.mkdir()

    for idx in range(12):
        slice_path = dicom_dir / f"slice_{idx:03d}.dcm"
        create_synthetic_dicom_slice(
            filename=slice_path,
            study_uid=study_uid,
            series_uid=series_uid,
            frame_of_ref_uid=for_uid,
            slice_index=idx,
            z_position_mm=float(idx) * 1.0,
            slice_thickness_mm=1.0,
        )
        ds = pydicom.dcmread(str(slice_path))
        ds.PatientName = "DOE^JOHN"
        ds.StudyDate = "20261201"
        ds.InstitutionName = "Test Hospital"
        ds.add_new((0x0009, 0x0010), "LO", "PRIVATE_TAG")
        guard.deidentify(ds)
        ds.save_as(str(slice_path), enforce_file_format=True)

    loaded = load_dicom_series(dicom_dir)
    assert loaded.quality_gate.passed is True
    assert loaded.volume_hu.shape == (32, 32, 12)
    assert np.allclose(loaded.spatial_orientation.spacing, (1.0, 1.0, 1.0))


def test_verify_compliance_flags_dirty_top_and_nested_datasets() -> None:
    guard = PHIGuard(hmac_key=TEST_KEY_A)
    ds = _base_spatial_dataset()
    ds.PatientName = "RAW^PATIENT"
    ds.PatientID = "RAW-123"
    ds.StudyDate = "20261201"
    ds.StationName = "SCANNER-1"
    ds.FrameOfReferenceUID = "1.2.3.4.5"
    ds.add_new((0x0009, 0x0010), "LO", "PRIVATE")

    nested = Dataset()
    nested.DeviceSerialNumber = "DEV-001"
    nested.SeriesTime = "120000"
    ds.ReferencedSeriesSequence = Sequence([nested])

    compliant, violations = guard.verify_compliance(ds)
    assert compliant is False
    joined = "\n".join(violations)
    assert "PatientName" in joined
    assert "PatientID" in joined
    assert "StudyDate" in joined
    assert "StationName" in joined
    assert "FrameOfReferenceUID" in joined
    assert "Private tag" in joined
    assert "ReferencedSeriesSequence[0]" in joined
    assert "DeviceSerialNumber" in joined
    assert "SeriesTime" in joined


def test_spatial_tag_corruption_raises_phi_guard_error(monkeypatch: pytest.MonkeyPatch) -> None:
    guard = PHIGuard(hmac_key=TEST_KEY_A)
    ds = _base_spatial_dataset()

    def corrupt_geometry(target_ds: Dataset) -> None:
        target_ds.PixelSpacing = [9.99, 9.99]

    monkeypatch.setattr(guard, "_scrub_dataset", corrupt_geometry)

    with pytest.raises(PHIGuardError, match="PixelSpacing"):
        guard.deidentify(ds)
