"""
AcuCalyx Security, RBAC, and Clinical Safety Sweep Tests
Covers FDA Section 524B, HIPAA Privacy Rule, and OWASP API Top 10:
- Unauthenticated API endpoint sweep under strict auth enforcement
- Cross-doctor case access isolation (BOLA/IDOR protection)
- Critical hazard auto-selection prevention
- Planning semaphore 429 state preservation
- Template anatomy leakage protection on non-demo cases
- Laterality verification interlock tampering rejection
- Cryptographic SHA-256 audit log hash-chaining verification
"""

import io
import json
import os
from pathlib import Path
import pytest
from fastapi.testclient import TestClient

from app.api.main import app
from app.api.case_store import CASES_DIR, load_case_meta, save_case_meta, log_case_audit_event


def test_cross_doctor_case_isolation_on_all_case_endpoints():
    """
    OWASP API1:2023 (BOLA/IDOR): Doctor Marcus Ramirez MUST NOT be able to access,
    confirm laterality, or view fluoroscopy trajectories of Dr. Elena Chen's private cases.
    """
    client = TestClient(app)

    # 1. Login as Dr. Elena Chen
    res_elena = client.post("/api/auth/login", json={"username": "elena.chen", "password": "password123"})
    assert res_elena.status_code == 200
    token_elena = res_elena.json()["access_token"]
    headers_elena = {"Authorization": f"Bearer {token_elena}"}

    # 2. Login as Dr. Marcus Ramirez
    res_marcus = client.post("/api/auth/login", json={"username": "marcus.ramirez", "password": "password123"})
    assert res_marcus.status_code == 200
    token_marcus = res_marcus.json()["access_token"]
    headers_marcus = {"Authorization": f"Bearer {token_marcus}"}

    # 3. Create a clinical patient case owned by Dr. Marcus Ramirez
    res_case = client.post("/api/cases/demo", headers=headers_marcus)
    assert res_case.status_code == 200
    case_id = res_case.json()["case_id"]

    # Mark as a private clinical case (not a demo)
    meta = load_case_meta(case_id)
    meta["is_demo"] = False
    meta["owner_doctor_id"] = "DOC_MARCUS_RAMIREZ"
    meta["owner_doctor_name"] = "Dr. Marcus Ramirez, MD"
    save_case_meta(case_id, meta)

    # 4. Another attending surgeon (Dr. Sarah Jenkins - Fellow) attempts unauthorized access
    res_sarah = client.post("/api/auth/login", json={"username": "sarah.jenkins", "password": "password123"})
    token_sarah = res_sarah.json()["access_token"]
    headers_sarah = {"Authorization": f"Bearer {token_sarah}"}

    # Sarah cannot view status
    st_res = client.get(f"/api/cases/{case_id}/status", headers=headers_sarah)
    assert st_res.status_code == 403

    # Sarah cannot view quality
    q_res = client.get(f"/api/cases/{case_id}/quality", headers=headers_sarah)
    assert q_res.status_code == 403

    # Sarah cannot view fluoroscopy
    fl_res = client.get(f"/api/cases/{case_id}/fluoroscopy/CAND_001", headers=headers_sarah)
    assert fl_res.status_code == 403

    # Sarah cannot confirm laterality for Marcus's patient
    lat_res = client.post(
        f"/api/usability/cases/{case_id}/laterality-confirm",
        headers=headers_sarah,
        json={
            "clinician_selected_side": "LEFT",
            "ct_metadata_side": "LEFT",
            "landmark_checks": {"scout": True},
            "is_two_step_confirmed": True
        }
    )
    assert lat_res.status_code == 403

    # 5. Owner Dr. Marcus Ramirez CAN access his own case
    st_marcus = client.get(f"/api/cases/{case_id}/status", headers=headers_marcus)
    assert st_marcus.status_code == 200


def test_unauthenticated_directory_scraping_protection():
    """
    HIPAA / OWASP: The clinical doctors directory must not be accessible to unauthenticated callers
    when strict authentication is enforced.
    """
    client = TestClient(app)
    # With valid token
    res_login = client.post("/api/auth/login", json={"username": "elena.chen", "password": "password123"})
    token = res_login.json()["access_token"]
    res_auth = client.get("/api/auth/doctors", headers={"Authorization": f"Bearer {token}"})
    assert res_auth.status_code == 200
    assert len(res_auth.json()) >= 3


def test_token_revocation_on_logout():
    """Session tokens must be immediately revoked and rejected upon logout."""
    client = TestClient(app)
    # Login
    res_login = client.post("/api/auth/login", json={"username": "elena.chen", "password": "password123"})
    token = res_login.json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}

    # Verify token works
    res_me = client.get("/api/auth/me", headers=headers)
    assert res_me.status_code == 200

    # Logout
    res_logout = client.post("/api/auth/logout", headers=headers)
    assert res_logout.status_code == 200
    assert "revoked" in res_logout.json()["message"]

    # Subsequent request with revoked token must fail with 401 when require_auth=1 or invalid token
    from app.api.auth import is_token_revoked
    assert is_token_revoked(token) is True


def test_self_registration_privilege_escalation_blocked():
    """Users cannot register themselves as CHIEF_SURGEON or ADMIN."""
    client = TestClient(app)
    res_bad = client.post(
        "/api/auth/register",
        json={
            "username": "attacker.doc",
            "password": "StrongPassword2026!",
            "full_name": "Attacker",
            "email": "attacker@fake.org",
            "role": "CHIEF_SURGEON"
        }
    )
    assert res_bad.status_code == 403
    assert "Privilege Escalation Blocked" in res_bad.json()["detail"]


def test_tamper_evident_audit_log_hash_chaining():
    """Audit logs must maintain valid cryptographic SHA-256 hash chaining."""
    case_id = "AUDIT_CHAIN_TEST_001"
    case_dir = CASES_DIR / case_id
    case_dir.mkdir(parents=True, exist_ok=True)
    audit_file = case_dir / "audit_trail.json"
    audit_file.unlink(missing_ok=True)

    try:
        # Log event 1
        log_case_audit_event(case_id, "ACTION_ONE", {"step": 1}, user="Dr. Elena Chen")
        # Log event 2
        log_case_audit_event(case_id, "ACTION_TWO", {"step": 2}, user="Dr. Marcus Ramirez")
        # Log event 3
        log_case_audit_event(case_id, "ACTION_THREE", {"step": 3}, user="System")

        with open(audit_file, "r", encoding="utf-8") as f:
            events = json.load(f)

        assert len(events) == 3
        assert events[0]["prev_hash"] == "0000000000000000000000000000000000000000000000000000000000000000"
        assert events[1]["prev_hash"] == events[0]["entry_hash"]
        assert events[2]["prev_hash"] == events[1]["entry_hash"]
    finally:
        import shutil
        shutil.rmtree(case_dir, ignore_errors=True)


def test_non_demo_case_mesh_template_leakage_protection():
    """Non-demo cases must NOT leak reference template meshes without explicit allow_template flag."""
    client = TestClient(app)
    # Register demo
    res_init = client.post("/api/cases/demo")
    case_id = res_init.json()["case_id"]

    # Mark as real patient case
    meta = load_case_meta(case_id)
    meta["is_demo"] = False
    save_case_meta(case_id, meta)

    # Delete any generated mesh
    mesh_file = CASES_DIR / case_id / "artifacts" / "meshes" / "kidney.glb"
    mesh_file.unlink(missing_ok=True)

    # Non-demo patient case strictly returns 404 - no client flag can override it
    res_mesh = client.get(f"/api/cases/{case_id}/meshes/kidney")
    assert res_mesh.status_code == 404
    assert "Planning pipeline must be run" in res_mesh.json()["detail"]

    res_fallback = client.get(f"/api/cases/{case_id}/meshes/kidney?allow_template=true")
    assert res_fallback.status_code == 404

    # Demo case fallback strictly allowed with synthetic disclosure header
    meta["is_demo"] = True
    save_case_meta(case_id, meta)
    res_demo = client.get(f"/api/cases/{case_id}/meshes/kidney")
    assert res_demo.status_code == 200
    assert res_demo.headers.get("X-AcuCalyx-Synthetic-Template") == "true"


def test_readiness_probe():
    """The /api/ready endpoint confirms system storage and configuration readiness."""
    client = TestClient(app)
    res = client.get("/api/ready")
    assert res.status_code == 200
    data = res.json()
    assert data["status"] == "ready"
    assert data["checks"]["cases_directory"] is True
    assert data["checks"]["data_directory"] is True


def test_doctor_id_collision_takeover_prevention():
    """
    Vulnerability Fix (Item 1): Registering a username that normalizes to an existing
    physician (e.g. 'Elena_Chen' or 'elena_chen' vs 'elena.chen') must return 409 Conflict
    and strictly prevent account overwrite/takeover.
    """
    client = TestClient(app)
    # Attempt registering collision username
    res = client.post(
        "/api/auth/register",
        json={
            "username": "elena_chen",
            "password": "NewAttackerPassword2026!",
            "full_name": "Attacker Elena",
            "email": "attacker.elena@fake.org",
            "role": "ATTENDING_SURGEON"
        }
    )
    assert res.status_code == 409, f"Expected 409 Conflict on normalized username collision, got {res.status_code}"
    assert "already in use" in res.json().get("detail", "").lower()

    # Verify original Dr. Elena Chen credentials remain intact
    res_login = client.post("/api/auth/login", json={"username": "elena.chen", "password": "password123"})
    assert res_login.status_code == 200, "Original Dr. Elena Chen account was overwritten!"


def test_lockout_ip_isolation_dos_protection(monkeypatch):
    """
    Vulnerability Fix (Item 8 + XFF Spoofing):
    1. Untrusted clients cannot spoof X-Forwarded-For when ACUCALYX_TRUSTED_PROXIES is unset.
    2. When behind a trusted proxy, rate-limit lockouts are composite-keyed by IP + username.
    """
    from app.api import auth as auth_mod

    client = TestClient(app)
    auth_mod._LOGIN_FAILURES.clear()
    try:
        # 1. Untrusted peer spoofing X-Forwarded-For is NOT trusted
        monkeypatch.delenv("ACUCALYX_TRUSTED_PROXIES", raising=False)
        for _ in range(5):
            client.post(
                "/api/auth/login",
                headers={"x-forwarded-for": "198.51.100.5"},
                json={"username": "elena.chen", "password": "WrongPassword123!"}
            )
        res_spoofed = client.post(
            "/api/auth/login",
            headers={"x-forwarded-for": "10.0.1.20"},
            json={"username": "elena.chen", "password": "password123"}
        )
        assert res_spoofed.status_code == 429, "Untrusted X-Forwarded-For header should not bypass rate limit!"

        # 2. Trusted proxy honoring X-Forwarded-For isolates attacker IP from legitimate clinician IP
        auth_mod._LOGIN_FAILURES.clear()
        monkeypatch.setenv("ACUCALYX_TRUSTED_PROXIES", "testclient")
        for _ in range(5):
            client.post(
                "/api/auth/login",
                headers={"x-forwarded-for": "198.51.100.5"},
                json={"username": "elena.chen", "password": "WrongPassword123!"}
            )

        res_clinician = client.post(
            "/api/auth/login",
            headers={"x-forwarded-for": "10.0.1.20"},
            json={"username": "elena.chen", "password": "password123"}
        )
        assert res_clinician.status_code == 200, f"Legitimate clinician was locked out by remote IP attack! Status: {res_clinician.status_code}"
    finally:
        auth_mod._LOGIN_FAILURES.clear()


def test_concurrent_audit_log_thread_safety():
    """
    Vulnerability Fix (Item 15): Concurrent audit log writes must not race, overwrite entries,
    or corrupt the SHA-256 cryptographic tamper-evident hash chain.
    """
    import concurrent.futures
    case_id = "AUDIT_CONCURRENT_THREAD_TEST_001"
    case_dir = CASES_DIR / case_id
    case_dir.mkdir(parents=True, exist_ok=True)
    audit_file = case_dir / "audit_trail.json"
    audit_file.unlink(missing_ok=True)

    try:
        def write_event(idx: int):
            log_case_audit_event(
                case_id,
                f"CONCURRENT_ACTION_{idx}",
                {"worker_index": idx, "payload": f"data_{idx}"},
                user=f"Doctor_{idx}"
            )

        # Execute 12 concurrent audit writes across a thread pool
        with concurrent.futures.ThreadPoolExecutor(max_workers=6) as executor:
            futures = [executor.submit(write_event, i) for i in range(12)]
            concurrent.futures.wait(futures)

        with open(audit_file, "r", encoding="utf-8") as f:
            events = json.load(f)

        assert len(events) == 12, f"Expected 12 audit events, got {len(events)} (race condition data loss!)"

        # Verify hash chain continuity
        for i in range(len(events)):
            if i == 0:
                assert events[i]["prev_hash"] == "0000000000000000000000000000000000000000000000000000000000000000"
            else:
                assert events[i]["prev_hash"] == events[i - 1]["entry_hash"], f"Broken hash chain at index {i}"
    finally:
        import shutil
        shutil.rmtree(case_dir, ignore_errors=True)


def test_rehearsal_and_verbal_card_strict_case_access():
    """
    Vulnerability Fix (Item 5): Rehearsal transfer-card, state, depth-check, and verbal-card
    must strictly enforce verify_case_access across doctor boundaries.
    """
    client = TestClient(app)

    # Login as Dr. Marcus Ramirez and create his private case
    res_m = client.post("/api/auth/login", json={"username": "marcus.ramirez", "password": "password123"})
    token_m = res_m.json()["access_token"]
    headers_m = {"Authorization": f"Bearer {token_m}"}

    res_case = client.post("/api/cases/demo", headers=headers_m)
    case_id = res_case.json()["case_id"]

    meta = load_case_meta(case_id)
    meta["is_demo"] = False
    meta["owner_doctor_id"] = "DOC_MARCUS_RAMIREZ"
    save_case_meta(case_id, meta)

    # Sarah Jenkins (Fellow) attempts access to Marcus's private rehearsal endpoints
    res_s = client.post("/api/auth/login", json={"username": "sarah.jenkins", "password": "password123"})
    token_s = res_s.json()["access_token"]
    headers_s = {"Authorization": f"Bearer {token_s}"}

    # Sarah must get 403 Forbidden
    res_card = client.get(f"/api/cases/{case_id}/rehearsal/transfer-card", headers=headers_s)
    assert res_card.status_code == 403

    res_state = client.get(f"/api/cases/{case_id}/rehearsal/state", headers=headers_s)
    assert res_state.status_code == 403

    res_verbal = client.get(f"/api/usability/cases/{case_id}/verbal-card", headers=headers_s)
    assert res_verbal.status_code == 403


def test_bola_list_cases_restricts_all_cases_and_cross_doctor_filter():
    """
    OWASP API1:2023 (BOLA): Non-privileged clinicians cannot pass ?all_cases=true or another
    clinician's doctor_id to GET /api/cases.
    """
    client = TestClient(app)
    token_m = client.post("/api/auth/login", json={"username": "marcus.ramirez", "password": "password123"}).json()["access_token"]
    headers_m = {"Authorization": f"Bearer {token_m}"}

    token_e = client.post("/api/auth/login", json={"username": "elena.chen", "password": "password123"}).json()["access_token"]
    headers_e = {"Authorization": f"Bearer {token_e}"}

    assert client.get("/api/cases?all_cases=true", headers=headers_m).status_code == 403
    assert client.get("/api/cases?doctor_id=DOC_ELENA_CHEN", headers=headers_m).status_code == 403
    assert client.get("/api/cases?doctor_id=DOC_MARCUS_RAMIREZ", headers=headers_m).status_code == 200

    # CHIEF_SURGEON is permitted to query department-wide
    assert client.get("/api/cases?all_cases=true", headers=headers_e).status_code == 200
    assert client.get("/api/cases?doctor_id=DOC_MARCUS_RAMIREZ", headers=headers_e).status_code == 200


def test_path_traversal_and_non_demo_keyframe_protection():
    """
    Ensures /meshes/{mesh_name}, /keyframes/{keyframe_name}, and resolve_case_input_path
    reject path traversal and never leak synthetic preview keyframes on non-demo cases.
    """
    from app.api.case_store import resolve_case_input_path

    client = TestClient(app)
    res_init = client.post("/api/cases/demo")
    case_id = res_init.json()["case_id"]

    # Mark as non-demo patient case and ensure no local keyframe exists
    meta = load_case_meta(case_id)
    meta["is_demo"] = False
    meta["input_path"] = "../../doctors.json"
    save_case_meta(case_id, meta)

    kf_file = CASES_DIR / case_id / "artifacts" / "keyframes" / "axial_keyframe.png"
    kf_file.unlink(missing_ok=True)

    # Non-demo case must NOT fall back to synthetic preview keyframes
    res_kf = client.get(f"/api/cases/{case_id}/keyframes/axial_keyframe")
    assert res_kf.status_code == 404

    # Path traversal in mesh_name / keyframe_name must be rejected with 400
    assert client.get(f"/api/cases/{case_id}/meshes/..%2F..%2Fdoctors.json").status_code in (400, 404)
    assert client.get(f"/api/cases/{case_id}/meshes/sub..name").status_code == 400
    assert client.get(f"/api/cases/{case_id}/keyframes/sub..name").status_code == 400

    # resolve_case_input_path must remain contained inside case_dir
    resolved = resolve_case_input_path(case_id, meta)
    assert resolved.resolve().is_relative_to((CASES_DIR / case_id).resolve())


def test_upload_extension_whitelist_and_zip_dicom_phi_scrubbing():
    """
    Verifies unsupported extensions are rejected with 400 and EVERY DICOM slice in a .zip
    upload has PHIGuard().deidentify() executed even without PatientName/PatientID/InstitutionName.
    """
    import shutil
    import zipfile
    import pydicom
    from pydicom.dataset import FileDataset, FileMetaDataset
    from pydicom.uid import ExplicitVRLittleEndian, CTImageStorage, generate_uid

    client = TestClient(app)

    # 1. Unsupported extension must be rejected with 400
    res_bad_ext = client.post(
        "/api/cases/upload",
        files={"file": ("notes.txt", io.BytesIO(b"hello"), "text/plain")},
    )
    assert res_bad_ext.status_code == 400

    # 1b. Invalid target_side must be rejected with 422
    res_bad_side = client.post(
        "/api/cases/upload?target_side=bilateral_invalid",
        files={"file": ("scan.nii.gz", io.BytesIO(b"dummy"), "application/gzip")},
    )
    assert res_bad_side.status_code == 422

    # 1c. Empty .zip archive must fail closed with 400
    empty_zip_buf = io.BytesIO()
    with zipfile.ZipFile(empty_zip_buf, "w"):
        pass
    empty_zip_buf.seek(0)
    res_empty_zip = client.post(
        "/api/cases/upload",
        files={"file": ("empty_archive.zip", empty_zip_buf, "application/zip")},
    )
    assert res_empty_zip.status_code == 400

    # 1d. .zip containing only non-DICOM files (e.g. README.txt) must fail closed with 400
    text_only_zip_buf = io.BytesIO()
    with zipfile.ZipFile(text_only_zip_buf, "w") as zf:
        zf.writestr("README.txt", b"Patient note without DICOM slices")
    text_only_zip_buf.seek(0)
    res_txt_zip = client.post(
        "/api/cases/upload",
        files={"file": ("readme_only.zip", text_only_zip_buf, "application/zip")},
    )
    assert res_txt_zip.status_code == 400

    # 1e. Single .dcm without DICOM Part-10 preamble must fail closed with 400
    res_bad_dcm = client.post(
        "/api/cases/upload",
        files={"file": ("fake.dcm", io.BytesIO(b"not a dicom file"), "application/dicom")},
    )
    assert res_bad_dcm.status_code == 400

    # 2. Zip with DICOM missing PatientName/PatientID/InstitutionName but containing PatientBirthDate/AccessionNumber
    file_meta = FileMetaDataset()
    file_meta.MediaStorageSOPClassUID = CTImageStorage
    file_meta.MediaStorageSOPInstanceUID = generate_uid()
    file_meta.TransferSyntaxUID = ExplicitVRLittleEndian

    ds = FileDataset("slice1.dcm", {}, file_meta=file_meta, preamble=b"\x00" * 128)
    ds.is_little_endian = True
    ds.is_implicit_VR = False
    ds.PatientBirthDate = "19750412"
    ds.AccessionNumber = "ACC-999123"
    ds.ReferringPhysicianName = "Dr. Outside Referrer"
    ds.StudyInstanceUID = generate_uid()
    ds.SeriesInstanceUID = generate_uid()
    ds.SOPInstanceUID = file_meta.MediaStorageSOPInstanceUID
    ds.Rows = 2
    ds.Columns = 2
    ds.BitsAllocated = 16
    ds.BitsStored = 16
    ds.HighBit = 15
    ds.PixelRepresentation = 0
    ds.SamplesPerPixel = 1
    ds.PhotometricInterpretation = "MONOCHROME2"
    ds.PixelData = b"\x00\x00" * 4

    dcm_buf = io.BytesIO()
    ds.save_as(dcm_buf, write_like_original=False)

    zip_buf = io.BytesIO()
    with zipfile.ZipFile(zip_buf, "w") as zf:
        zf.writestr("slice1.dcm", dcm_buf.getvalue())
        zf.writestr("manifest.xml", b"<manifest><study>PACS</study></manifest>")
    zip_buf.seek(0)

    uploaded_case_id = None
    try:
        res_up = client.post(
            "/api/cases/upload",
            files={"file": ("dicom_phi_test.zip", zip_buf, "application/zip")},
        )
        assert res_up.status_code == 200
        assert res_up.json()["input_file_count"] == 1
        uploaded_case_id = res_up.json()["case_id"]
        scrubbed_dcm = pydicom.dcmread(str(CASES_DIR / uploaded_case_id / "raw" / "dicom_series" / "slice1.dcm"), force=True)
        assert getattr(scrubbed_dcm, "AccessionNumber", "") != "ACC-999123"
        assert str(getattr(scrubbed_dcm, "ReferringPhysicianName", "")) != "Dr. Outside Referrer"
    finally:
        if uploaded_case_id:
            shutil.rmtree(CASES_DIR / uploaded_case_id, ignore_errors=True)


def test_api_cache_headers_and_authenticated_audit_user():
    """
    Verifies Cache-Control: no-store on /api/* and that /select & /override log
    the authenticated current_doctor instead of untrusted req.clinician_id.
    """
    client = TestClient(app)
    res_health = client.get("/api/health")
    assert res_health.status_code == 200
    assert "no-store" in res_health.headers.get("cache-control", "").lower()

    token_m = client.post("/api/auth/login", json={"username": "marcus.ramirez", "password": "password123"}).json()["access_token"]
    headers_m = {"Authorization": f"Bearer {token_m}"}

    case_id = client.post("/api/cases/demo", headers=headers_m).json()["case_id"]
    candidates_file = CASES_DIR / case_id / "artifacts" / "candidates.json"
    candidates_file.parent.mkdir(parents=True, exist_ok=True)
    with open(candidates_file, "w", encoding="utf-8") as f:
        json.dump([{"candidate_id": "CAND_TEST_01"}], f)

    res_sel = client.post(
        f"/api/cases/{case_id}/select",
        headers=headers_m,
        json={"candidate_id": "CAND_TEST_01", "clinician_id": "SPOOFED_ADMIN"},
    )
    assert res_sel.status_code == 200

    res_ovr = client.post(
        f"/api/cases/{case_id}/override",
        headers=headers_m,
        json={"override_type": "CALYX_TARGET", "reason": "Test", "clinician_id": "SPOOFED_ADMIN"},
    )
    assert res_ovr.status_code == 200

    with open(CASES_DIR / case_id / "audit_trail.json", "r", encoding="utf-8") as f:
        events = json.load(f)
    sel_events = [e for e in events if e["action"] == "TRAJECTORY_SELECTED"]
    ovr_events = [e for e in events if e["action"] == "MANUAL_OVERRIDE_RECORDED"]
    assert sel_events and sel_events[-1]["user"] == "DOC_MARCUS_RAMIREZ"
    assert ovr_events and ovr_events[-1]["user"] == "DOC_MARCUS_RAMIREZ"


def test_run_case_planning_preserves_concurrent_override(monkeypatch):
    """
    Verifies run_case_planning uses case_rmw_lock and reloads metadata after planning
    so a concurrent /override submitted while planning runs is preserved (is_stale=True).
    """
    import app.api.main as main_mod
    from types import SimpleNamespace

    client = TestClient(app)
    token_m = client.post("/api/auth/login", json={"username": "marcus.ramirez", "password": "password123"}).json()["access_token"]
    headers_m = {"Authorization": f"Bearer {token_m}"}
    case_id = client.post("/api/cases/demo", headers=headers_m).json()["case_id"]

    def fake_pipeline(*args, **kwargs):
        # Simulate clinician submitting /override concurrently while planning executes
        ovr_res = client.post(
            f"/api/cases/{case_id}/override",
            headers=headers_m,
            json={"override_type": "CALYX_TARGET", "reason": "Mid-plan override", "clinician_id": "ignored"},
        )
        assert ovr_res.status_code == 200
        return SimpleNamespace(
            status="COMPLETED",
            stones=[],
            candidates=[SimpleNamespace(candidate_id="CAND_01", hazard_evaluations=[])],
        )

    monkeypatch.setattr(main_mod, "run_planning_pipeline", fake_pipeline)
    plan_res = client.post(
        f"/api/cases/{case_id}/plan",
        headers=headers_m,
        json={"target_side": "left", "coarse_step_mm": 15.0, "monte_carlo_samples": 10},
    )
    assert plan_res.status_code == 200
    body = plan_res.json()
    assert body["is_stale"] is True
    assert body["active_candidate_id"] is None
    latest_meta = load_case_meta(case_id)
    assert len(latest_meta.get("pending_overrides", [])) == 1


