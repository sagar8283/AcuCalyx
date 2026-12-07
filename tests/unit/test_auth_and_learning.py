"""
Unit Tests for AcuCalyx Doctor Authentication, Patient Privacy Isolation,
and Privacy-Preserving Federated Learning / Differential Privacy.
"""

import pytest
from fastapi.testclient import TestClient
from app.api.main import app
from app.api.auth import hash_password, verify_password, create_access_token, verify_access_token
from acucalyx.ai.federated_learning import TrajectoryScoringModel, DifferentialPrivacyEngine, DifferentialPrivacyConfig
import numpy as np

client = TestClient(app)


def test_password_hashing_and_tokens():
    salt, pwd_hash = hash_password("SecretSurgeon2026!")
    assert verify_password("SecretSurgeon2026!", salt, pwd_hash) is True
    assert verify_password("WrongPassword!", salt, pwd_hash) is False

    token = create_access_token("DOC_TEST", "dr.test", "ATTENDING_SURGEON")
    payload = verify_access_token(token)
    assert payload is not None
    assert payload["sub"] == "DOC_TEST"
    assert payload["usr"] == "dr.test"


def test_doctor_login_endpoint():
    res = client.post("/api/auth/login", json={"username": "elena.chen", "password": "password123"})
    assert res.status_code == 200
    data = res.json()
    assert "access_token" in data
    assert data["doctor"]["username"] == "elena.chen"
    assert data["doctor"]["role"] == "CHIEF_SURGEON"


def test_doctor_patient_privacy_isolation():
    # Login as Marcus Ramirez
    res_m = client.post("/api/auth/login", json={"username": "marcus.ramirez", "password": "password123"})
    assert res_m.status_code == 200
    token_m = res_m.json()["access_token"]
    headers_m = {"Authorization": f"Bearer {token_m}"}

    # Create demo case for Marcus Ramirez
    res_case = client.post("/api/cases/demo", headers=headers_m)
    assert res_case.status_code == 200
    marcus_case = res_case.json()
    assert marcus_case["owner_doctor_id"] == "DOC_MARCUS_RAMIREZ"

    # Marcus queries cases -> must see his case
    res_list = client.get("/api/cases", headers=headers_m)
    assert res_list.status_code == 200
    cases_for_marcus = res_list.json()
    for c in cases_for_marcus:
        # Strict isolation: Marcus must only see Marcus's cases
        assert c["owner_doctor_id"] == "DOC_MARCUS_RAMIREZ"


def test_federated_learning_overview_and_local_training():
    # Get overview
    res = client.get("/api/learning/overview")
    assert res.status_code == 200
    overview = res.json()
    assert "privacy_guarantee" in overview
    assert overview["privacy_guarantee"]["hipaa_safe_harbor_verified"] is True
    assert "weights" in overview

    # Run local DP training step
    res_train = client.post("/api/learning/train-local", json={"epochs": 1, "learning_rate": 0.05})
    assert res_train.status_code == 200
    train_data = res_train.json()
    assert train_data["status"] == "success"
    assert "privacy_proof_hash" in train_data
    assert "epsilon_consumed" in train_data
    assert train_data["epsilon_consumed"] > 0

    # Verify audit log contains entry
    res_audit = client.get("/api/learning/audit")
    assert res_audit.status_code == 200
    audit_data = res_audit.json()
    assert len(audit_data["audit_trail"]) > 0
    latest_entry = audit_data["audit_trail"][0]
    assert latest_entry["l2_grad_norm_after_clip"] <= 1.0001  # Bounded by clip norm


def test_dp_sgd_mathematical_guarantees():
    cfg = DifferentialPrivacyConfig(clip_norm=1.0, noise_multiplier=1.45)
    engine = DifferentialPrivacyEngine(cfg)
    
    # Large gradient that must be clipped
    grad_w = np.array([5.0, 5.0, 5.0, 5.0, 5.0, 5.0, 5.0])
    grad_b = 2.0
    
    noisy_w, noisy_b, pre_norm, post_norm = engine.privatize_gradients(grad_w, grad_b, num_samples=10)
    
    assert pre_norm > 10.0
    assert post_norm <= 1.0001  # Clipped to sensitivity C = 1.0
    assert not np.array_equal(grad_w, noisy_w)  # Noise was added


def test_demo_profiles_and_demo_login_lifecycle(monkeypatch):
    monkeypatch.delenv("ACUCALYX_ENV", raising=False)
    monkeypatch.delenv("ACUCALYX_DEMO_MODE", raising=False)

    res_profiles = client.get("/api/auth/demo-profiles")
    assert res_profiles.status_code == 200
    profiles = res_profiles.json()
    assert len(profiles) >= 3
    for p in profiles:
        assert "password" not in p
        assert "salt_hex" not in p
        assert "password_hash_hex" not in p

    res_login = client.post("/api/auth/demo-login", json={"username": "marcus.ramirez"})
    assert res_login.status_code == 200
    body = res_login.json()
    assert body["doctor"]["doctor_id"] == "DOC_MARCUS_RAMIREZ"
    assert body["access_token"]
    assert "acucalyx_token" in res_login.cookies

    res_unknown = client.post("/api/auth/demo-login", json={"username": "nonexistent.doc"})
    assert res_unknown.status_code == 404

    # Disabled in production unless ACUCALYX_DEMO_MODE=1
    monkeypatch.setenv("ACUCALYX_ENV", "production")
    assert client.get("/api/auth/demo-profiles").status_code == 403
    assert client.post("/api/auth/demo-login", json={"username": "marcus.ramirez"}).status_code == 403

    monkeypatch.setenv("ACUCALYX_DEMO_MODE", "1")
    assert client.get("/api/auth/demo-profiles").status_code == 200
    assert client.post("/api/auth/demo-login", json={"username": "marcus.ramirez"}).status_code == 200


def test_register_validation_email_username_and_npi():
    base_payload = {
        "username": "valid.doc01",
        "password": "ValidPassword2026!",
        "full_name": "Dr. Valid Test",
        "npi": "1234567890",
        "email": "valid.doc01@hospital.org",
    }

    bad_email = {**base_payload, "email": "not-an-email"}
    assert client.post("/api/auth/register", json=bad_email).status_code == 422

    bad_username = {**base_payload, "username": "../bad"}
    assert client.post("/api/auth/register", json=bad_username).status_code == 422

    bad_npi = {**base_payload, "npi": "12345"}
    assert client.post("/api/auth/register", json=bad_npi).status_code == 422


def test_revoked_token_mtime_reload_and_concurrent_registration(monkeypatch):
    import concurrent.futures
    from app.api import auth as auth_mod

    monkeypatch.delenv("ACUCALYX_ENV", raising=False)
    auth_mod._ENDPOINT_RATE_CALLS.clear()

    def register_worker(idx: int):
        uname = f"concurrent.doc{idx}"
        return client.post(
            "/api/auth/register",
            json={
                "username": uname,
                "password": "StrongPassword2026!",
                "full_name": f"Dr. Concurrent {idx}",
                "npi": f"100000000{idx}",
                "email": f"{uname}@hospital.org",
            },
        )

    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as executor:
        results = list(executor.map(register_worker, range(4)))

    assert all(r.status_code == 200 for r in results)
    doctors = auth_mod._ensure_doctors_db()
    for idx in range(4):
        assert any(d.username == f"concurrent.doc{idx}" for d in doctors.values())

    # Simulate external disk modification to revoked_tokens.json -> mtime reload
    import json
    import os
    import time

    tok = create_access_token("DOC_TEST_MTIME", "mtime.doc", "ATTENDING_SURGEON")
    assert auth_mod.is_token_revoked(tok) is False
    auth_mod.revoke_token(tok)
    assert auth_mod.is_token_revoked(tok) is True

    # Write a brand-new signature directly to REVOKED_TOKENS_FILE without calling revoke_token()
    ext_tok = create_access_token("DOC_EXT_MTIME", "ext.doc", "ATTENDING_SURGEON")
    ext_sig = ext_tok.split(".")[1]
    assert ext_sig not in auth_mod._REVOKED_TOKEN_EXPIRIES

    existing_disk = {}
    if auth_mod.REVOKED_TOKENS_FILE.is_file():
        existing_disk = json.loads(auth_mod.REVOKED_TOKENS_FILE.read_text(encoding="utf-8"))
    existing_disk[ext_sig] = time.time() + 3600
    auth_mod.REVOKED_TOKENS_FILE.write_text(json.dumps(existing_disk), encoding="utf-8")

    # Ensure filesystem mtime strictly advances beyond cached mtime
    bumped_mtime = max(time.time(), auth_mod._REVOKED_CACHE_MTIME + 2.0)
    os.utime(auth_mod.REVOKED_TOKENS_FILE, (bumped_mtime, bumped_mtime))

    assert auth_mod.is_token_revoked(ext_tok) is True
    assert ext_sig in auth_mod._REVOKED_TOKEN_EXPIRIES

