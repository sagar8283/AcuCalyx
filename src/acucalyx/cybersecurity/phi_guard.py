"""AcuCalyx DICOM PS 3.15 Annex E Basic Application Level Confidentiality Profile Guard.

Enforces HIPAA Privacy Rule compliance and DICOM PS 3.15 de-identification
while preserving 100% of mandatory spatial geometry tags for surgical PCNL planning.
Provides deterministic keyed HMAC-SHA256 research pseudonymization.
"""

from __future__ import annotations

import hashlib
import hmac
import os
import re
import secrets

_EPHEMERAL_DEV_SECRET = secrets.token_bytes(32)
import warnings
from enum import Enum
from typing import Any, Dict, List, Optional, Set, Tuple

import pydicom
from pydicom.dataset import Dataset

_PSEUDO_UID_ROOT = "1.2.826.0.1.3680043.9.7548"
_PSEUDO_UID_PATTERN = re.compile(rf"{re.escape(_PSEUDO_UID_ROOT)}\.[0-9]+")


class PHIGuardError(ValueError):
    """Raised when PHI scrubbing violates spatial geometry integrity invariants."""


class DeIdentificationAction(str, Enum):
    """DICOM PS 3.15 Annex E standard attribute action codes."""

    D = "D"  # Replace with dummy non-zero value
    Z = "Z"  # Replace with zero or zero-length value
    X = "X"  # Remove element completely
    K = "K"  # Keep element unchanged (mandatory for spatial planning)
    U = "U"  # Replace with consistent pseudo-UID


class HMACPseudonymizer:
    """Provides deterministic, cryptographic research pseudonymization."""

    def __init__(self, secret_key: bytes) -> None:
        self.secret_key = secret_key

    def pseudonymize_id(self, original_id: str, prefix: str = "ACU") -> str:
        """Deterministically map a patient MRN/ID to a pseudonymous research ID."""
        if re.fullmatch(rf"{re.escape(prefix)}-[0-9A-F]{{8}}", original_id):
            return original_id
        digest = hmac.new(self.secret_key, original_id.encode("utf-8"), hashlib.sha256).hexdigest()
        return f"{prefix}-{digest[:8].upper()}"

    def pseudonymize_uid(self, original_uid: str, root: str = _PSEUDO_UID_ROOT) -> str:
        """Deterministically map a DICOM UID to an ISO-compliant pseudo-UID."""
        if re.fullmatch(rf"{re.escape(root)}\.[0-9]+", original_uid):
            return original_uid
        digest = hmac.new(self.secret_key, original_uid.encode("utf-8"), hashlib.sha256).hexdigest()
        # Convert first 12 hex chars to decimal int string
        decimal_suffix = str(int(digest[:12], 16))
        return f"{root}.{decimal_suffix}"


class DeIdentificationProfile:
    """DICOM PS 3.15 Annex E Action Table for PCNL Surgical Planning."""

    # Mandatory spatial tags that MUST be retained (K) for accurate 3D trajectory calculation
    MANDATORY_SPATIAL_TAGS = {
        (0x0028, 0x0030): "PixelSpacing",
        (0x0018, 0x0050): "SliceThickness",
        (0x0020, 0x0032): "ImagePositionPatient",
        (0x0020, 0x0037): "ImageOrientationPatient",
        (0x0028, 0x0010): "Rows",
        (0x0028, 0x0011): "Columns",
        (0x0028, 0x1052): "RescaleIntercept",
        (0x0028, 0x1053): "RescaleSlope",
        (0x0028, 0x0004): "PhotometricInterpretation",
        (0x0028, 0x0100): "BitsAllocated",
        (0x0028, 0x0101): "BitsStored",
        (0x0028, 0x0102): "HighBit",
        (0x0028, 0x0103): "PixelRepresentation",
        (0x0008, 0x0060): "Modality",
        (0x0020, 0x0013): "InstanceNumber",
        (0x0020, 0x0030): "ImagePosition",
    }

    # Direct PHI tags to be sanitized per Annex E
    PHI_ACTION_MAP: Dict[Tuple[int, int], DeIdentificationAction] = {
        (0x0010, 0x0010): DeIdentificationAction.D,  # PatientName
        (0x0010, 0x0020): DeIdentificationAction.D,  # PatientID
        (0x0010, 0x0030): DeIdentificationAction.Z,  # PatientBirthDate
        (0x0010, 0x0040): DeIdentificationAction.Z,  # PatientSex
        (0x0010, 0x1010): DeIdentificationAction.Z,  # PatientAge
        (0x0008, 0x0020): DeIdentificationAction.Z,  # StudyDate
        (0x0008, 0x0021): DeIdentificationAction.Z,  # SeriesDate
        (0x0008, 0x0022): DeIdentificationAction.Z,  # AcquisitionDate
        (0x0008, 0x0023): DeIdentificationAction.Z,  # ContentDate
        (0x0008, 0x002A): DeIdentificationAction.Z,  # AcquisitionDateTime
        (0x0008, 0x0030): DeIdentificationAction.Z,  # StudyTime
        (0x0008, 0x0031): DeIdentificationAction.Z,  # SeriesTime
        (0x0008, 0x0032): DeIdentificationAction.Z,  # AcquisitionTime
        (0x0008, 0x0033): DeIdentificationAction.Z,  # ContentTime
        (0x0010, 0x1000): DeIdentificationAction.X,  # OtherPatientIDs
        (0x0010, 0x1001): DeIdentificationAction.X,  # OtherPatientNames
        (0x0010, 0x1005): DeIdentificationAction.X,  # PatientBirthName
        (0x0010, 0x1040): DeIdentificationAction.X,  # PatientAddress
        (0x0010, 0x1060): DeIdentificationAction.X,  # PatientMotherBirthName
        (0x0010, 0x21B0): DeIdentificationAction.X,  # AdditionalPatientHistory
        (0x0010, 0x4000): DeIdentificationAction.X,  # PatientComments
        (0x0008, 0x0080): DeIdentificationAction.X,  # InstitutionName
        (0x0008, 0x0081): DeIdentificationAction.X,  # InstitutionAddress
        (0x0008, 0x0090): DeIdentificationAction.X,  # ReferringPhysicianName
        (0x0008, 0x1010): DeIdentificationAction.X,  # StationName
        (0x0008, 0x1030): DeIdentificationAction.X,  # StudyDescription
        (0x0008, 0x103E): DeIdentificationAction.X,  # SeriesDescription
        (0x0008, 0x1040): DeIdentificationAction.X,  # InstitutionalDepartmentName
        (0x0008, 0x1048): DeIdentificationAction.X,  # PhysicianOfRecord
        (0x0008, 0x1050): DeIdentificationAction.X,  # PerformingPhysicianName
        (0x0008, 0x1070): DeIdentificationAction.X,  # OperatorsName
        (0x0018, 0x1000): DeIdentificationAction.X,  # DeviceSerialNumber
        (0x0020, 0x4000): DeIdentificationAction.X,  # ImageComments
        (0x0032, 0x1032): DeIdentificationAction.X,  # RequestingPhysician
        (0x0008, 0x0050): DeIdentificationAction.D,  # AccessionNumber
        (0x0020, 0x000D): DeIdentificationAction.U,  # StudyInstanceUID
        (0x0020, 0x000E): DeIdentificationAction.U,  # SeriesInstanceUID
        (0x0020, 0x0052): DeIdentificationAction.U,  # FrameOfReferenceUID
        (0x0008, 0x0018): DeIdentificationAction.U,  # SOPInstanceUID
    }


_INSECURE_DEID_SECRETS = {
    "ACUCALYX_CANONICAL_TEST_SECRET_2026",
    "ACUCALYX_SECURE_DEID_HMAC_PROD_DEPLOYMENT_KEY_2026",
    "generate_strong_secret_with_openssl_rand_hex_32",
}


class PHIGuard:
    """Executes PS 3.15 Annex E de-identification and verifies privacy compliance."""

    def __init__(self, hmac_key: Optional[bytes] = None) -> None:
        env_key = os.getenv("ACUCALYX_DEID_SECRET")
        is_prod = os.environ.get("ACUCALYX_ENV") == "production"

        if is_prod and (not env_key or env_key in _INSECURE_DEID_SECRETS):
            raise RuntimeError(
                "Production Security Violation (FDA Section 524B / HIPAA PS 3.15): "
                "ACUCALYX_DEID_SECRET environment variable must be set to a unique secure random secret in production mode."
            )

        if hmac_key:
            selected_key = hmac_key
        elif env_key:
            selected_key = env_key.encode("utf-8")
        else:
            warnings.warn(
                "PHIGuard: Using ephemeral random development secret. In clinical/production deployments, "
                "set the ACUCALYX_DEID_SECRET environment variable to prevent deterministic pseudonym recovery.",
                RuntimeWarning,
                stacklevel=2,
            )
            selected_key = _EPHEMERAL_DEV_SECRET
        self.pseudonymizer = HMACPseudonymizer(selected_key)

    def _scrub_dataset(self, ds: Dataset) -> None:
        """Recursively scrub PHI and private tags while leaving spatial geometry untouched."""
        for tag_obj in list(ds.keys()):
            if tag_obj.is_private:
                del ds[tag_obj]
                continue

            elem = ds[tag_obj]
            if elem.VR == "SQ" and elem.value:
                for item in elem.value:
                    self._scrub_dataset(item)
                continue

            tag = (tag_obj.group, tag_obj.element)
            if tag in DeIdentificationProfile.MANDATORY_SPATIAL_TAGS:
                continue

            action = DeIdentificationProfile.PHI_ACTION_MAP.get(tag)
            if action is None:
                continue

            if action == DeIdentificationAction.X:
                del ds[tag_obj]
            elif action == DeIdentificationAction.Z:
                elem.value = ""
            elif action == DeIdentificationAction.D:
                if tag == (0x0010, 0x0010):  # PatientName
                    elem.value = "ANONYMIZED^PCNL"
                elif tag == (0x0010, 0x0020):  # PatientID
                    elem.value = self.pseudonymizer.pseudonymize_id(str(elem.value))
                elif tag == (0x0008, 0x0050):  # AccessionNumber
                    elem.value = self.pseudonymizer.pseudonymize_id(str(elem.value), prefix="ACC")
            elif action == DeIdentificationAction.U:
                elem.value = self.pseudonymizer.pseudonymize_uid(str(elem.value))

    @staticmethod
    def _normalize_spatial_value(val: Any) -> Any:
        """Normalize pydicom MultiValue/sequence values for reliable equality checks."""
        if isinstance(val, (list, tuple)):
            return tuple(PHIGuard._normalize_spatial_value(v) for v in val)
        return val

    @classmethod
    def _snapshot_spatial_tags(
        cls, ds: Dataset, path: str = ""
    ) -> Dict[Tuple[str, Tuple[int, int]], Any]:
        """Recursively snapshot all MANDATORY_SPATIAL_TAGS keyed by (sequence_path, tag)."""
        snapshot: Dict[Tuple[str, Tuple[int, int]], Any] = {}
        for tag_obj in ds.keys():
            elem = ds[tag_obj]
            if elem.VR == "SQ" and elem.value:
                seq_name = elem.keyword or str(tag_obj)
                for idx, item in enumerate(elem.value):
                    sub_path = f"{path}/{seq_name}[{idx}]" if path else f"{seq_name}[{idx}]"
                    snapshot.update(cls._snapshot_spatial_tags(item, sub_path))
                continue

            tag = (tag_obj.group, tag_obj.element)
            if tag in DeIdentificationProfile.MANDATORY_SPATIAL_TAGS:
                snapshot[(path, tag)] = cls._normalize_spatial_value(elem.value)
        return snapshot

    def deidentify(self, ds: Dataset) -> Dataset:
        """Apply PS 3.15 Annex E profile to an in-memory pydicom Dataset."""
        spatial_before = self._snapshot_spatial_tags(ds)
        self._scrub_dataset(ds)
        spatial_after = self._snapshot_spatial_tags(ds)

        for (path, tag), before_val in spatial_before.items():
            if (path, tag) not in spatial_after:
                loc = f"{path}." if path else ""
                name = DeIdentificationProfile.MANDATORY_SPATIAL_TAGS[tag]
                raise PHIGuardError(
                    f"Mandatory spatial tag {loc}{name} {tag} was removed during de-identification."
                )
            if spatial_after[(path, tag)] != before_val:
                loc = f"{path}." if path else ""
                name = DeIdentificationProfile.MANDATORY_SPATIAL_TAGS[tag]
                raise PHIGuardError(
                    f"Mandatory spatial tag {loc}{name} {tag} was modified during de-identification."
                )

        # Tag de-identification header (max 64 chars for VR LO)
        ds.PatientIdentityRemoved = "YES"
        ds.DeidentificationMethod = "DICOM PS 3.15 Annex E + AcuCalyx HMAC"

        return ds

    def _verify_dataset_compliance(
        self, ds: Dataset, violations: List[str], path: str = ""
    ) -> None:
        """Recursively verify PS 3.15 compliance across top-level and nested sequences."""
        prefix = f"{path}: " if path else ""
        for tag_obj in ds.keys():
            if tag_obj.is_private:
                violations.append(f"{prefix}Private tag {tag_obj} still present.")
                continue

            elem = ds[tag_obj]
            if elem.VR == "SQ" and elem.value:
                seq_name = elem.keyword or str(tag_obj)
                for idx, item in enumerate(elem.value):
                    sub_path = f"{path}/{seq_name}[{idx}]" if path else f"{seq_name}[{idx}]"
                    self._verify_dataset_compliance(item, violations, sub_path)
                continue

            tag = (tag_obj.group, tag_obj.element)
            if tag in DeIdentificationProfile.MANDATORY_SPATIAL_TAGS:
                val = elem.value
                if val is None or val == "" or (isinstance(val, (list, tuple)) and len(val) == 0):
                    violations.append(f"{prefix}Mandatory spatial tag {tag} was blanked or corrupted.")
                continue

            action = DeIdentificationProfile.PHI_ACTION_MAP.get(tag)
            if action is None:
                continue

            if action == DeIdentificationAction.X:
                violations.append(f"{prefix}Forbidden PHI tag {elem.keyword or tag} {tag} still present.")
            elif action == DeIdentificationAction.Z:
                if elem.value not in (None, ""):
                    violations.append(
                        f"{prefix}Zeroed PHI tag {elem.keyword or tag} {tag} is non-empty: '{elem.value}'."
                    )
            elif action == DeIdentificationAction.D:
                val = str(elem.value)
                if tag == (0x0010, 0x0010):  # PatientName
                    if val != "ANONYMIZED^PCNL" and not val.startswith("ACU-"):
                        violations.append(f"{prefix}Unsanitized PatientName: '{val}'.")
                elif tag == (0x0010, 0x0020):  # PatientID
                    if not val.startswith("ACU-"):
                        violations.append(f"{prefix}Unsanitized PatientID: '{val}'.")
                elif tag == (0x0008, 0x0050):  # AccessionNumber
                    if not val.startswith("ACC-"):
                        violations.append(f"{prefix}Unsanitized AccessionNumber: '{val}'.")
            elif action == DeIdentificationAction.U:
                val = str(elem.value)
                if not _PSEUDO_UID_PATTERN.fullmatch(val):
                    violations.append(
                        f"{prefix}Unsanitized UID {elem.keyword or tag} {tag}: '{val}'."
                    )

    def verify_compliance(self, ds: Dataset) -> Tuple[bool, List[str]]:
        """Verify that direct PHI tags have been scrubbed and spatial tags preserved."""
        violations: List[str] = []
        self._verify_dataset_compliance(ds, violations)
        is_compliant = len(violations) == 0
        return is_compliant, violations
