"""
AcuCalyx API: Authoritative Case Store and Path Containment Manager

Provides central, thread-safe, secure management of case records, metadata,
and audit logs with strict directory traversal prevention and input validation.
"""

from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
import json
import logging
from pathlib import Path
import re
import secrets
import shutil
import threading
import time
from typing import Any, Dict, Iterator, Optional

from fastapi import Depends, HTTPException
from app.api.auth import Doctor, get_current_doctor

_CASE_META_LOCK = threading.Lock()
_AUDIT_LOG_LOCK = threading.Lock()
_CASE_LOCKS_GUARD = threading.Lock()
_CASE_LOCKS: Dict[str, threading.RLock] = {}


def get_case_lock(case_id: str) -> threading.RLock:
    """Returns a reentrant per-case lock for serialized read-modify-write operations."""
    c_id = validate_case_id(case_id)
    with _CASE_LOCKS_GUARD:
        lock = _CASE_LOCKS.get(c_id)
        if lock is None:
            lock = threading.RLock()
            _CASE_LOCKS[c_id] = lock
        return lock


@contextmanager
def case_rmw_lock(case_id: str) -> Iterator[None]:
    """Context manager holding the per-case RMW lock for the given case_id."""
    lock = get_case_lock(case_id)
    with lock:
        yield


def _atomic_replace_with_retry(src_path: Path, dst_path: Path, max_attempts: int = 5) -> None:
    """Atomic file replacement with exponential backoff retry for Windows WinError 32 resilience."""
    for attempt in range(max_attempts):
        try:
            src_path.replace(dst_path)
            return
        except OSError:
            if attempt == max_attempts - 1:
                raise
            time.sleep(0.02 * (2 ** attempt))

logger = logging.getLogger("acucalyx.case_store")

BASE_DIR = Path(__file__).resolve().parent.parent.parent
CASES_DIR = BASE_DIR / "data" / "cases"
CASES_DIR.mkdir(parents=True, exist_ok=True)

CASE_ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]{3,64}$")


def validate_case_id(case_id: str) -> str:
    """
    Validates case_id against strict alphanumeric regex to block path traversal.
    Raises HTTP 400 if malformed or containing path separators.
    """
    if not case_id or not CASE_ID_PATTERN.match(case_id):
        raise HTTPException(
            status_code=400,
            detail=f"Invalid case identifier (case_id) '{case_id}'. Must be 3-64 alphanumeric characters, underscores, or hyphens."
        )
    return case_id


def get_case_dir(case_id: str) -> Path:
    """
    Resolves case directory path and verifies strict boundary containment within CASES_DIR.
    Uses is_relative_to to prevent sibling directory prefix attacks.
    """
    c_id = validate_case_id(case_id)
    case_dir = (CASES_DIR / c_id).resolve()
    base_dir = CASES_DIR.resolve()
    if not case_dir.is_relative_to(base_dir):
        raise HTTPException(status_code=400, detail="Security violation: case path traversal detected.")
    return case_dir


def get_case_meta_path(case_id: str) -> Path:
    """Returns absolute path to case_meta.json within validated case directory."""
    return get_case_dir(case_id) / "case_meta.json"


def resolve_case_input_path(case_id: str, meta: Optional[Dict[str, Any]] = None) -> Path:
    """
    Resolve the source imaging path (NIfTI volume or DICOM directory) for a case
    in a fully portable, container-friendly, cross-platform manner while strictly
    enforcing containment inside case_dir.
    """
    if meta is None:
        meta = load_case_meta(case_id)
    case_dir = get_case_dir(case_id)
    resolved_case_dir = case_dir.resolve()

    raw_p = meta.get("input_path")
    if raw_p:
        p = Path(str(raw_p))
        # 1. Direct path only if strictly contained within case_dir
        try:
            resolved_p = p.resolve()
            if resolved_p.is_relative_to(resolved_case_dir) and resolved_p.exists():
                return resolved_p
        except Exception:
            pass

        # 2. Relative to case_dir (with strict containment)
        if not p.is_absolute():
            cand = (case_dir / p).resolve()
            if cand.is_relative_to(resolved_case_dir) and cand.exists():
                return cand

        # 3. Safe basename fallback inside case_dir (handles cross-host paths without escaping)
        safe_name = Path(str(raw_p).replace("\\", "/")).name
        if safe_name and safe_name not in (".", ".."):
            cand_raw = (case_dir / "raw" / safe_name).resolve()
            if cand_raw.is_relative_to(resolved_case_dir) and cand_raw.exists():
                return cand_raw

            cand_direct = (case_dir / safe_name).resolve()
            if cand_direct.is_relative_to(resolved_case_dir) and cand_direct.exists():
                return cand_direct

    # 4. Fallback search inside case_dir/raw
    raw_dir = (case_dir / "raw").resolve()
    if raw_dir.is_relative_to(resolved_case_dir) and raw_dir.is_dir():
        phantom_p = (raw_dir / "phantom.nii.gz").resolve()
        if phantom_p.is_relative_to(resolved_case_dir) and phantom_p.exists():
            return phantom_p
        for f in sorted(raw_dir.glob("*.nii*")):
            if f.is_file() and f.resolve().is_relative_to(resolved_case_dir):
                return f.resolve()
        for d in sorted(raw_dir.iterdir()):
            if d.is_dir() and d.resolve().is_relative_to(resolved_case_dir) and any(d.glob("*.dcm")):
                return d.resolve()
        if any(raw_dir.glob("*.dcm")):
            return raw_dir

    # 5. Default fallback path within case_dir
    return (case_dir / "raw" / "phantom.nii.gz").resolve()


def enrich_case_patient_metadata(meta: Dict[str, Any], doctor_id: Optional[str] = None, doctor_name: Optional[str] = None) -> Dict[str, Any]:
    """Ensures case metadata has patient privacy partitioning and clinical context without fabricating demographics."""
    if "owner_doctor_id" not in meta or not meta["owner_doctor_id"]:
        meta["owner_doctor_id"] = doctor_id or "DOC_ELENA_CHEN"
    if "owner_doctor_name" not in meta or not meta["owner_doctor_name"]:
        meta["owner_doctor_name"] = doctor_name or "Dr. Elena Chen, MD, FACS"
    if "patient_id" not in meta:
        meta["patient_id"] = f"PT-{meta.get('case_id', 'UNKNOWN')[-6:]}"
    if "patient_age" not in meta:
        meta["patient_age"] = None
    if "patient_sex" not in meta:
        meta["patient_sex"] = "UNKNOWN"
    if "clinical_indication" not in meta:
        meta["clinical_indication"] = "Unspecified - Pending Clinical Review"
    if "privacy_status" not in meta:
        meta["privacy_status"] = "RESTRICTED_ATTENDING_ONLY"
    return meta


def load_case_meta(case_id: str) -> Dict[str, Any]:
    """Loads authoritative case metadata JSON."""
    meta_path = get_case_meta_path(case_id)
    if not meta_path.is_file():
        raise HTTPException(status_code=404, detail=f"Case '{case_id}' not found.")
    try:
        with open(meta_path, "r", encoding="utf-8") as f:
            data = json.load(f)
            return enrich_case_patient_metadata(data)
    except Exception as e:
        logger.error(f"Failed to read metadata for case {case_id}: {e}")
        raise HTTPException(status_code=500, detail=f"Failed to read metadata for case '{case_id}'.")


def save_case_meta(case_id: str, meta: Dict[str, Any]) -> None:
    """Persists authoritative case metadata JSON atomically with ISO-8601 UTC timestamp and lock protection."""
    meta_path = get_case_meta_path(case_id)
    meta_path.parent.mkdir(parents=True, exist_ok=True)
    meta["updated_at"] = datetime.now(timezone.utc).isoformat()
    temp_path = meta_path.with_suffix(f".tmp_{secrets.token_hex(4)}")
    with _CASE_META_LOCK:
        with open(temp_path, "w", encoding="utf-8") as f:
            json.dump(meta, f, indent=2)
        _atomic_replace_with_retry(temp_path, meta_path)


def log_case_audit_event(case_id: str, action: str, details: Dict[str, Any], user: str = "System") -> None:
    """
    Appends an auditable event to case audit_trail.json using atomic writes,
    preserving corruption backups, and maintaining cryptographic SHA-256 tamper-evident hash chaining.
    Entire read-modify-hash-write cycle is protected by _AUDIT_LOG_LOCK to eliminate race conditions.
    """
    case_dir = get_case_dir(case_id)
    audit_path = case_dir / "audit_trail.json"

    with _AUDIT_LOG_LOCK:
        events = []
        prev_hash = "0000000000000000000000000000000000000000000000000000000000000000"
        if audit_path.is_file():
            try:
                with open(audit_path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    if isinstance(data, list):
                        events = data
                        if events and isinstance(events[-1], dict) and "entry_hash" in events[-1]:
                            prev_hash = events[-1]["entry_hash"]
            except Exception as e:
                logger.warning(f"Corrupt audit trail detected for {case_id}: {e}. Creating safety backup.")
                backup_path = audit_path.with_suffix(f".bak_{datetime.now(timezone.utc).strftime('%Y%m%d%H%M%S')}")
                try:
                    shutil.copy2(audit_path, backup_path)
                except Exception:
                    pass
                events = [{"warning": "CORRUPT_AUDIT_LOG_PRESERVED_TO_BACKUP", "original_error": str(e)}]

        now_iso = datetime.now(timezone.utc).isoformat()
        canonical_details = json.dumps(details, sort_keys=True, separators=(",", ":"))
        hash_payload = f"{prev_hash}|{now_iso}|{user}|{action}|{canonical_details}"
        entry_hash = hashlib.sha256(hash_payload.encode("utf-8")).hexdigest()

        events.append({
            "timestamp": now_iso,
            "user": user,
            "action": action,
            "details": details,
            "prev_hash": prev_hash,
            "entry_hash": entry_hash
        })
        temp_audit = audit_path.with_suffix(f".tmp_{secrets.token_hex(4)}")
        with open(temp_audit, "w", encoding="utf-8") as f:
            json.dump(events, f, indent=2)
        _atomic_replace_with_retry(temp_audit, audit_path)


class CaseStore:
    """Object-oriented wrapper providing filtered case listings and doctor privacy scoping."""

    def __init__(self, cases_dir: Path = CASES_DIR):
        self.cases_dir = cases_dir
        self.cases_dir.mkdir(parents=True, exist_ok=True)

    def list_all_cases(self) -> list[Dict[str, Any]]:
        """Returns metadata for all cases stored locally."""
        results = []
        for folder in sorted(self.cases_dir.iterdir()):
            if folder.is_dir():
                meta_file = folder / "case_meta.json"
                if meta_file.is_file():
                    try:
                        with open(meta_file, "r", encoding="utf-8") as f:
                            meta = json.load(f)
                        meta = enrich_case_patient_metadata(meta)
                        results.append(meta)
                    except Exception as e:
                        logger.warning(f"Failed to read case {folder.name}: {e}")
        return results

    def list_cases_for_doctor(self, doctor_id: str, is_admin: bool = False) -> list[Dict[str, Any]]:
        """
        Enforces strict patient data privacy isolation.
        A physician can only view their own assigned cases, unless administrator.
        """
        all_cases = self.list_all_cases()
        if is_admin or not doctor_id:
            return all_cases
        return [c for c in all_cases if c.get("owner_doctor_id") == doctor_id]



def verify_case_access(case_id: str, current_doctor: Doctor = Depends(get_current_doctor)) -> Dict[str, Any]:
    """
    Enforces Object-Level Authorization (BOLA/IDOR protection per OWASP API1:2023).
    Restricts access to the assigned physician unless Chief Surgeon or Administrator.
    Demo/phantom cases are universally accessible for rehearsal and training if registered.
    """
    meta = load_case_meta(case_id)

    if meta.get("is_demo", False):
        return meta
    doc_role = getattr(current_doctor, "role", "")
    doc_id = getattr(current_doctor, "doctor_id", "")
    if doc_role not in ("CHIEF_SURGEON", "ADMIN"):
        owner_id = meta.get("owner_doctor_id")
        if owner_id and owner_id != doc_id:
            raise HTTPException(
                status_code=403,
                detail=f"Access denied: Case '{case_id}' belongs to another clinician's private partition."
            )
    return meta
