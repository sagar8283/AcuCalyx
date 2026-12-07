"""
Regression tests for the ingestion quality gate and `acucalyx qc` (T1 PR 1).

- `qc` on a NIfTI raised AttributeError (NIfTIVolumeResult has no quality_gate)
- the NIfTI gate counted rows instead of slices
- the DICOM gate never received kernel / contrast metadata, and could not be inspected
  without an exception being raised
"""

import argparse

import nibabel as nib
import numpy as np
import pydicom
import pytest
from pydicom.uid import generate_uid

from acucalyx.cli import handle_qc
from acucalyx.ingestion.dicom import InconsistentGeometryError, load_dicom_series
from acucalyx.ingestion.nifti import evaluate_nifti_quality_gate, load_research_nifti
from tests.unit.test_dicom_ingestion import create_synthetic_dicom_slice


# ---------------------------------------------------------------------------
# NIfTI quality gate + `acucalyx qc`
# ---------------------------------------------------------------------------

def _write_nifti(path, shape, voxel_mm=(1.0, 1.0, 1.0)):
    data = np.full(shape, 40.0, dtype=np.float32)
    data[2:6, 2:6, 1:3] = 300.0
    affine = np.diag([*voxel_mm, 1.0])
    img = nib.Nifti1Image(data, affine)
    img.set_sform(affine, code=1)
    nib.save(img, str(path))
    return path


def _run_qc(path):
    args = argparse.Namespace(dicom_dir=None, input=str(path), verbose=False)
    with pytest.raises(SystemExit) as exc:
        handle_qc(args)
    return exc.value.code


def test_nifti_gate_counts_slices_on_axis_2(tmp_path):
    few_slices = load_research_nifti(_write_nifti(tmp_path / "few.nii.gz", (20, 20, 5)))
    qg = evaluate_nifti_quality_gate(few_slices.volume_hu, few_slices.spatial_orientation)
    assert qg.passed is False
    assert any("found 5" in r for r in qg.rejection_reasons)

    # 5 rows but 20 slices is perfectly fine; the old code rejected it
    many_slices = load_research_nifti(_write_nifti(tmp_path / "many.nii.gz", (5, 20, 20)))
    qg = evaluate_nifti_quality_gate(many_slices.volume_hu, many_slices.spatial_orientation)
    assert not any("Insufficient slices" in r for r in qg.rejection_reasons)


def test_cli_qc_passes_good_nifti(tmp_path, capsys):
    code = _run_qc(_write_nifti(tmp_path / "good.nii.gz", (30, 30, 20), (0.8, 0.8, 1.0)))
    out = capsys.readouterr().out
    assert code == 0
    assert "PASSED" in out


def test_cli_qc_rejects_thick_slice_nifti_without_traceback(tmp_path, capsys):
    code = _run_qc(_write_nifti(tmp_path / "thick.nii.gz", (30, 30, 20), (1.0, 1.0, 3.0)))
    out = capsys.readouterr().out
    assert code == 1
    assert "REJECTED" in out
    assert "exceeds safe limit" in out


def test_cli_qc_rejects_too_few_slices(tmp_path, capsys):
    code = _run_qc(_write_nifti(tmp_path / "few.nii.gz", (30, 30, 5)))
    out = capsys.readouterr().out
    assert code == 1
    assert "Insufficient slices" in out


# ---------------------------------------------------------------------------
# DICOM gate propagation
# ---------------------------------------------------------------------------

def _make_series(directory, n=12, **attrs):
    study, series, frame = generate_uid(), generate_uid(), generate_uid()
    for k in range(n):
        fp = directory / f"s{k:03d}.dcm"
        create_synthetic_dicom_slice(
            filename=fp, study_uid=study, series_uid=series, frame_of_ref_uid=frame,
            slice_index=k, z_position_mm=float(k), slice_thickness_mm=1.0,
        )
        if attrs:
            ds = pydicom.dcmread(str(fp))
            for key, value in attrs.items():
                setattr(ds, key, value)
            ds.save_as(str(fp), enforce_file_format=True)
    return directory


def test_dicom_kernel_and_contrast_are_forwarded_to_quality_gate(tmp_path):
    res = load_dicom_series(_make_series(tmp_path, ConvolutionKernel="B30f", ContrastBolusAgent="Omnipaque 350"))
    assert res.quality_gate.reconstruction_kernel == "B30f"
    assert res.quality_gate.is_contrast_enhanced is True


def test_dicom_without_contrast_agent_is_reported_non_contrast(tmp_path):
    res = load_dicom_series(_make_series(tmp_path))
    assert res.quality_gate.is_contrast_enhanced is False


def test_failed_dicom_gate_raises_by_default(tmp_path):
    series = _make_series(tmp_path, GantryDetectorTilt=15.0)
    with pytest.raises(InconsistentGeometryError, match="Gantry tilt"):
        load_dicom_series(series)


def test_failed_dicom_gate_is_inspectable_with_raise_on_fail_false(tmp_path):
    series = _make_series(tmp_path, GantryDetectorTilt=15.0)
    res = load_dicom_series(series, raise_on_fail=False)
    assert res.quality_gate.passed is False
    assert any("Gantry tilt" in r for r in res.quality_gate.rejection_reasons)
    assert res.volume_hu.shape[2] == 12
