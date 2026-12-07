"""Unit tests for AcuCalyx Federated Learning & Differential Privacy correctness."""

from __future__ import annotations

import concurrent.futures
import json
import math
from pathlib import Path

import numpy as np
import pytest

import acucalyx.ai.federated_learning as fl
from acucalyx.ai.federated_learning import (
    DifferentialPrivacyConfig,
    DifferentialPrivacyEngine,
    FEATURE_NAMES,
    FederatedCoordinator,
    PrivacyBudgetExhausted,
    TrajectoryScoringModel,
)


def test_rdp_accountant_monotonic_decreasing_and_analytical_match() -> None:
    cfg = DifferentialPrivacyConfig(noise_multiplier=1.0, target_delta=1e-5, total_epsilon_cap=100.0)
    engine = DifferentialPrivacyEngine(cfg)

    assert engine.compute_privacy_spent(0) == 0.0

    # Strictly monotonic in steps T
    eps_t1 = engine.compute_privacy_spent(1)
    eps_t2 = engine.compute_privacy_spent(2)
    eps_t5 = engine.compute_privacy_spent(5)
    assert 0.0 < eps_t1 < eps_t2 < eps_t5

    # Exact analytical optimum for full-batch Gaussian at sigma=1.0, T=1, delta=1e-5:
    # alpha* = 1 + sqrt(2 * ln(1/delta)), eps* = 0.5 + sqrt(2 * ln(1/delta)) ~= 5.3013
    expected_eps = 0.5 + math.sqrt(2.0 * math.log(1e5))
    assert abs(eps_t1 - expected_eps) < 1e-3

    # Strictly decreasing in sigma
    eps_low_sigma = DifferentialPrivacyEngine(
        DifferentialPrivacyConfig(noise_multiplier=0.8, target_delta=1e-5)
    ).compute_privacy_spent(3)
    eps_mid_sigma = DifferentialPrivacyEngine(
        DifferentialPrivacyConfig(noise_multiplier=1.45, target_delta=1e-5)
    ).compute_privacy_spent(3)
    eps_high_sigma = DifferentialPrivacyEngine(
        DifferentialPrivacyConfig(noise_multiplier=3.0, target_delta=1e-5)
    ).compute_privacy_spent(3)
    assert eps_low_sigma > eps_mid_sigma > eps_high_sigma > 0.0


def test_per_example_clipping_and_gaussian_noise_calibration() -> None:
    C = 1.0
    sigma_mult = 1.5
    N = 10
    cfg = DifferentialPrivacyConfig(clip_norm=C, noise_multiplier=sigma_mult)
    engine = DifferentialPrivacyEngine(cfg)

    # One outlier gradient (norm >> C) and nine small gradients
    per_ex_w = np.zeros((N, len(FEATURE_NAMES)), dtype=np.float64)
    per_ex_b = np.zeros(N, dtype=np.float64)
    per_ex_w[0] = np.full(len(FEATURE_NAMES), 100.0)
    per_ex_b[0] = 50.0

    rng = np.random.default_rng(42)
    noisy_w, noisy_b, pre_norm, post_norm = engine.privatize_gradients(
        per_ex_w, per_ex_b, num_samples=N, rng=rng
    )
    assert pre_norm > 100.0
    assert post_norm <= C + 1e-6

    # Verify noise std == (sigma_mult * C) / N on zero gradients
    zero_w = np.zeros((N, len(FEATURE_NAMES)), dtype=np.float64)
    zero_b = np.zeros(N, dtype=np.float64)
    stat_rng = np.random.default_rng(12345)
    draws_w = []
    draws_b = []
    for _ in range(400):
        nw, nb, _, _ = engine.privatize_gradients(zero_w, zero_b, num_samples=N, rng=stat_rng)
        draws_w.append(nw)
        draws_b.append(nb)

    expected_std = (sigma_mult * C) / N
    empirical_std_w = float(np.std(np.array(draws_w)))
    empirical_std_b = float(np.std(np.array(draws_b)))
    assert math.isclose(empirical_std_w, expected_std, rel_tol=0.15)
    assert math.isclose(empirical_std_b, expected_std, rel_tol=0.15)


def test_compute_per_example_gradients_matches_mean_gradient() -> None:
    model = TrajectoryScoringModel()
    X = np.array([
        [0.4, 0.8, 0.9, 0.2, 0.5, 1.0, 0.7],
        [0.6, 0.4, 0.5, 0.5, 0.3, 0.7, 0.4],
    ])
    y = np.array([0.9, 0.3])

    gw, gb, loss = model.compute_gradients(X, y)
    per_w, per_b, per_loss = model.compute_per_example_gradients(X, y)

    assert per_w.shape == (2, len(FEATURE_NAMES))
    assert per_b.shape == (2,)
    assert math.isclose(loss, per_loss, rel_tol=1e-9)
    assert np.allclose(np.mean(per_w, axis=0), gw)
    assert math.isclose(float(np.mean(per_b)), gb, rel_tol=1e-9)


def test_privacy_budget_exhausted_raises_without_mutation(tmp_path: Path) -> None:
    state_path = tmp_path / "budget_state.json"
    cfg = DifferentialPrivacyConfig(noise_multiplier=1.45, target_delta=1e-5, total_epsilon_cap=4.0)
    coord = FederatedCoordinator(state_file=state_path, config=cfg)

    # First step at sigma=1.45, delta=1e-5 is ~3.57 <= 4.0 -> succeeds
    res1 = coord.train_local_model_step("DOC_1", "Dr. One", [[0.5] * 7], [0.9])
    assert res1["status"] == "success"
    weights_snapshot = coord.global_model.weights.copy()
    steps_snapshot = coord.num_steps
    eps_snapshot = coord.cumulative_epsilon_spent

    # Second step exceeds cap=4.0 -> must raise without mutating state
    with pytest.raises(PrivacyBudgetExhausted):
        coord.train_local_model_step("DOC_1", "Dr. One", [[0.5] * 7], [0.9])

    assert np.array_equal(coord.global_model.weights, weights_snapshot)
    assert coord.num_steps == steps_snapshot
    assert coord.cumulative_epsilon_spent == eps_snapshot


def test_no_fabricated_metrics_and_explicit_synthetic_fallback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(fl, "STATE_FILE", tmp_path / "monkeypatched_state.json")
    coord = FederatedCoordinator()

    overview_before = coord.get_overview()
    assert overview_before["num_steps"] == 0
    assert overview_before["privacy_guarantee"]["current_epsilon_spent"] == 0.0
    assert overview_before["consensus_accuracy"] is None
    assert overview_before["evaluation_basis"] == "SYNTHETIC_REFERENCE_SET"
    assert overview_before["rounds_history"] == []
    assert overview_before["recent_audit_log"] == []

    # Opting out of synthetic fallback raises ValueError on empty input
    with pytest.raises(ValueError):
        coord.train_local_model_step(
            "DOC_1", "Dr. One", [], [], allow_synthetic_fallback=False
        )

    # Opting in records data_source="SYNTHETIC" and cases_trained=0
    res_syn = coord.train_local_model_step(
        "DOC_1", "Dr. One", [], [], allow_synthetic_fallback=True
    )
    assert res_syn["data_source"] == "SYNTHETIC"
    assert res_syn["cases_trained"] == 0
    assert res_syn["evaluation_basis"] == "SYNTHETIC_REFERENCE_SET"
    assert isinstance(res_syn["consensus_accuracy"], float)
    assert coord.audit_log[-1].data_source == "SYNTHETIC"
    assert coord.audit_log[-1].cases_trained == 0


def test_concurrent_16_threads_atomic_persistence_and_corrupt_recovery(tmp_path: Path) -> None:
    state_path = tmp_path / "concurrent_state.json"
    cfg = DifferentialPrivacyConfig(noise_multiplier=1.45, target_delta=1e-5, total_epsilon_cap=500.0)
    coord = FederatedCoordinator(state_file=state_path, config=cfg)

    def worker(idx: int) -> str:
        res = coord.train_local_model_step(
            doctor_id=f"DOC_{idx}",
            doctor_name=f"Dr. {idx}",
            case_features=[[0.4, 0.8, 0.9, 0.2, 0.5, 1.0, 0.7]],
            case_labels=[0.95],
        )
        return res["status"]

    with concurrent.futures.ThreadPoolExecutor(max_workers=16) as pool:
        statuses = list(pool.map(worker, range(16)))

    assert all(s == "success" for s in statuses)
    assert coord.num_steps == 16
    assert coord.current_round == 17
    assert len(coord.history) == 16

    persisted = json.loads(state_path.read_text(encoding="utf-8"))
    assert persisted["num_steps"] == 16
    assert persisted["current_round"] == 17

    # Corrupt JSON file is tolerated on reload
    state_path.write_text("{corrupt json", encoding="utf-8")
    recovered = FederatedCoordinator(state_file=state_path, config=cfg)
    assert recovered.num_steps == 0
    assert recovered.cumulative_epsilon_spent == 0.0
