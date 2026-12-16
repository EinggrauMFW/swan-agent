"""Tests for the I3 mesh diagnostic figure (src/swanagent/mesh_figure.py).

Constructs synthetic triangular meshes directly with numpy + ``mesh.write_triangle``,
so no Triangle dependency is required.
"""
from __future__ import annotations

import builtins
import importlib
import json
from pathlib import Path

import numpy as np
import pytest

from swanagent import mesh as MS
from swanagent import mesh_figure as MF


def _grid_mesh(
    x0: float,
    y0: float,
    x1: float,
    y1: float,
    nx: int = 12,
    ny: int = 8,
    *,
    graded: bool = False,
):
    """Build a valid CCW triangular mesh from a structured grid (no Triangle needed)."""
    if graded:
        # Smoothly finer toward x1 (east coast)
        s = np.linspace(0.0, 1.0, nx) ** 0.7
        xs = x0 + (x1 - x0) * s
    else:
        xs = np.linspace(x0, x1, nx)
    ys = np.linspace(y0, y1, ny)
    X, Y = np.meshgrid(xs, ys)
    nodes = np.column_stack([X.ravel(), Y.ravel()])

    tris = []
    for j in range(ny - 1):
        for i in range(nx - 1):
            a = j * nx + i
            b = a + 1
            c = a + nx
            d = c + 1
            # Alternate diagonals slightly or keep consistent CCW split
            tris.append([a, b, d])
            tris.append([a, d, c])
    tris = np.asarray(tris, int)

    markers = np.zeros(len(nodes), int)
    for j in range(ny):
        for i in range(nx):
            idx = j * nx + i
            if i == 0:
                markers[idx] = 1                  # open west side
            elif i == nx - 1 or j == 0 or j == ny - 1:
                markers[idx] = MS.LAND_MARKER     # land / closed sides

    # Sloping depth: deep in west, shallow in east
    depth = 30.0 * (1.0 - 0.9 * (nodes[:, 0] - x0) / max(x1 - x0, 1e-9))
    return nodes, tris, markers, depth


def test_import_without_matplotlib(monkeypatch):
    """Module must import cleanly when matplotlib is unavailable."""
    real_import = builtins.__import__

    def fake_import(name, *args, **kwargs):
        if name == "matplotlib" or name.startswith("matplotlib."):
            raise ImportError("no matplotlib")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", fake_import)
    importlib.reload(MF)
    assert hasattr(MF, "plot_mesh_diagnostic")
    monkeypatch.undo()
    importlib.reload(MF)


def test_plot_mesh_diagnostic_cartesian_zones_and_points(tmp_path):
    pytest.importorskip("matplotlib")
    nodes, tris, markers, depth = _grid_mesh(0.0, 0.0, 6000.0, 4000.0, nx=15, ny=10, graded=True)
    stem = tmp_path / "bay_cart"
    MS.write_triangle(stem, nodes, tris, markers, depth, fmt="%.3f")

    zones = [
        {"name": "harbour", "bbox": [4500.0, 400.0, 5600.0, 1200.0]},
        {"name": "headland", "bbox": [4000.0, 2600.0, 5500.0, 3800.0]},
    ]
    points = [
        {"name": "OFFSHORE", "x": 1000.0, "y": 2000.0},
        {"name": "BAY", "x": 3000.0, "y": 2000.0},
        {"name": "EXTRA_PT", "x": 4800.0, "y": 800.0},  # 5th candidate: capped at 4 insets
    ]
    saved = MF.plot_mesh_diagnostic(stem, zones=zones, points=points)
    assert saved == tmp_path / "bay_cart_mesh_diag.png"
    assert saved.is_file() and saved.stat().st_size > 5_000

    sidecar_path = saved.with_suffix(".json")
    assert sidecar_path.is_file()
    sc = json.loads(sidecar_path.read_text(encoding="utf-8"))
    assert sc["figure_id"] == "I3"
    assert sc["units"]["depth"] == "m"
    assert any("bay_cart.bot" in s for s in sc["sources"])


def test_plot_mesh_diagnostic_spherical_and_default_finest_inset(tmp_path):
    pytest.importorskip("matplotlib")
    nodes, tris, markers, depth = _grid_mesh(106.0, -7.4, 106.6, -6.9, nx=12, ny=10, graded=True)
    stem = tmp_path / "bay_sph"
    MS.write_triangle(stem, nodes, tris, markers, depth, fmt="%.6f")

    out = tmp_path / "custom_diag.png"
    saved = MF.plot_mesh_diagnostic(stem, out=out)
    assert saved == out
    assert saved.is_file() and saved.stat().st_size > 5_000

    sc = json.loads(saved.with_suffix(".json").read_text(encoding="utf-8"))
    assert sc["figure_id"] == "I3"
    assert "QA PASS" in sc["caption"]


def test_plot_mesh_diagnostic_without_bot_file(tmp_path):
    """Works gracefully when <stem>.bot is absent (falls back to element size)."""
    pytest.importorskip("matplotlib")
    nodes, tris, markers, _ = _grid_mesh(0.0, 0.0, 4000.0, 3000.0, nx=10, ny=8)
    stem = tmp_path / "nobot"
    MS.write_triangle(stem, nodes, tris, markers, depth=None, fmt="%.3f")

    saved = MF.plot_mesh_diagnostic(
        stem,
        points=[{"name": "P1", "x": 2000.0, "y": 1500.0}],
    )
    assert saved.is_file() and saved.stat().st_size > 5_000
    sc = json.loads(saved.with_suffix(".json").read_text(encoding="utf-8"))
    assert "depth" not in sc["units"]
    assert sc["figure_id"] == "I3"


def test_plot_mesh_diagnostic_failing_mesh_marks_fail(tmp_path):
    """A sliver mesh that fails mesh.quality still renders and reports QA FAIL."""
    pytest.importorskip("matplotlib")
    # Sliver triangle with > 143 deg angle
    P = np.array([[0.0, 0.0], [1000.0, 0.0], [500.0, 20.0], [500.0, -800.0]])
    T = np.array([[0, 1, 2], [0, 3, 1]])
    M = np.array([1, MS.LAND_MARKER, MS.LAND_MARKER, MS.LAND_MARKER])
    D = np.array([20.0, 5.0, 10.0, 25.0])
    stem = tmp_path / "sliver"
    MS.write_triangle(stem, P, T, M, D, fmt="%.2f")

    saved = MF.plot_mesh_diagnostic(stem)
    assert saved.is_file()
    sc = json.loads(saved.with_suffix(".json").read_text(encoding="utf-8"))
    assert "QA FAIL" in sc["caption"]
