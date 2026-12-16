"""Tests for heuristic unstructured mesh runtime estimator (src/swanagent/mesh_cost.py)."""
from __future__ import annotations

import math

import pytest

from swanagent import mesh_cost as MC


def test_calibration_pelabuhanratu_nonstationary():
    """examples/pelabuhanratu_mesh.yaml: 5,529 nodes, 38 freq, 36 dir, 216 steps -> 16 min."""
    res = MC.estimate_runtime(5529, 38, 36, n_steps=216, stationary=False, threads=1)
    assert math.isclose(res["seconds"], 960.0, rel_tol=1e-4)
    assert res["label"] == "about 16 min"
    assert res["warn"] is False
    assert "heuristic" in res["basis"].lower()
    assert "guess" in res["basis"].lower()


def test_calibration_pelabuhanratu_stationary():
    """Pelabuhan Ratu 9,926-node stationary peak test -> 41 s serial."""
    res = MC.estimate_runtime(9926, 38, 36, stationary=True, threads=1)
    assert math.isclose(res["seconds"], 41.0, rel_tol=1e-4)
    assert res["label"] == "about 41 s"
    assert res["warn"] is False


def test_thread_scaling_exponent():
    """OpenMP scaling follows threads ** 0.8 (documented guess)."""
    t1 = MC.estimate_runtime(10_000, 38, 36, n_steps=100, stationary=False, threads=1)["seconds"]
    t4 = MC.estimate_runtime(10_000, 38, 36, n_steps=100, stationary=False, threads=4)["seconds"]
    assert math.isclose(t1 / t4, 4.0 ** 0.8, rel_tol=1e-3)


def test_warning_thresholds():
    """warn=True above 50,000 nodes or above 1 hour estimated."""
    # High node count, short stationary run (< 1 h)
    r_nodes = MC.estimate_runtime(50_001, 38, 36, stationary=True, threads=1)
    assert r_nodes["seconds"] < 3600.0
    assert r_nodes["warn"] is True

    # Under 50,000 nodes, long non-stationary run (> 1 h)
    r_time = MC.estimate_runtime(10_000, 38, 36, n_steps=500, stationary=False, threads=1)
    assert r_time["seconds"] > 3600.0
    assert r_time["warn"] is True
    assert "h" in r_time["label"]

    # Boundary: exactly 50,000 nodes and < 1 h -> no warning
    r_ok = MC.estimate_runtime(50_000, 38, 36, stationary=True, threads=1)
    assert r_ok["seconds"] < 3600.0
    assert r_ok["warn"] is False


def test_return_keys_and_duration_labels():
    small = MC.estimate_runtime(50, 10, 12, stationary=True, threads=1)
    assert set(small) == {"seconds", "label", "basis", "warn"}
    assert small["label"] == "under 1 s"

    med = MC.estimate_runtime(5000, 38, 36, n_steps=50, stationary=False, threads=1)
    assert "min" in med["label"]


def test_invalid_inputs_raise():
    with pytest.raises(ValueError):
        MC.estimate_runtime(0, 38, 36)
    with pytest.raises(ValueError):
        MC.estimate_runtime(100, 0, 36)
    with pytest.raises(ValueError):
        MC.estimate_runtime(100, 38, 0)
    with pytest.raises(ValueError):
        MC.estimate_runtime(100, 38, 36, n_steps=0, stationary=False)
    with pytest.raises(ValueError):
        MC.estimate_runtime(100, 38, 36, threads=0)
