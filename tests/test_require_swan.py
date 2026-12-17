"""RUN-02: with SWANAGENT_REQUIRE_SWAN=1, every required solver node must have a passing call.

Synthetic cases run in a sealed temporary project (own pytest.ini, rootdir and confcutdir) with
a copy of tests/conftest.py whose REQUIRED_SOLVER_TESTS is replaced in the copy only."""
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

TESTS = Path(__file__).resolve().parent
REPO = TESTS.parent
CASES = '''import pytest
def test_ok(): pass
def test_neutral(): pytest.skip("fixture unavailable")
def test_lower(): pytest.skip("no swan executable")
def test_upper(): pytest.skip("no SWAN executable")
@pytest.mark.xfail(reason="x")
def test_xfail(): assert False
def test_other(): pytest.skip("not required")
'''


def _env(require):
    env = {k: v for k, v in os.environ.items()
           if not k.startswith("SWANAGENT_") and k not in ("PYTEST_ADDOPTS", "PYTEST_PLUGINS")}
    env.update(SWANAGENT_REQUIRE_SWAN=require, PYTEST_DISABLE_PLUGIN_AUTOLOAD="1",
               PYTHONDONTWRITEBYTECODE="1")
    return env


def _run(proj, required, require="1", args=()):
    proj.mkdir(parents=True, exist_ok=True)
    hook = (TESTS / "conftest.py").read_text(encoding="utf-8")
    (proj / "conftest.py").write_text(hook + f"\nREQUIRED_SOLVER_TESTS = {list(required)!r}\n",
                                      encoding="utf-8")
    (proj / "test_x.py").write_text(CASES, encoding="utf-8")
    (proj / "pytest.ini").write_text("[pytest]\n", encoding="utf-8")
    cmd = [sys.executable, "-m", "pytest", "-q", "-rs", "-p", "no:cacheprovider",
           "-c", str(proj / "pytest.ini"), "--rootdir", str(proj), "--confcutdir", str(proj), *args]
    p = subprocess.run(cmd, cwd=proj, env=_env(require), stdout=subprocess.PIPE,
                       stderr=subprocess.STDOUT, text=True, errors="replace")
    return p.returncode, p.stdout


@pytest.fixture(params=["plain", "parent-ini", "parent-pyproject"])
def proj(request, tmp_path):
    """The sealed project, alone or nested under an unrelated pytest config."""
    if request.param == "parent-ini":
        (tmp_path / "pytest.ini").write_text("[pytest]\naddopts = -x\n", encoding="utf-8")
    elif request.param == "parent-pyproject":
        (tmp_path / "pyproject.toml").write_text("[tool.pytest.ini_options]\ntestpaths = ['nowhere']\n",
                                                 encoding="utf-8")
    return tmp_path / "outer" / "proj"


def test_positive_control_passes(proj):
    code, out = _run(proj, ["test_x.py::test_ok"])
    assert code == 0, out
    assert "required solver tests passed: 1/1" in out and "PASS test_x.py::test_ok" in out, out


@pytest.mark.parametrize("node", ["test_neutral", "test_lower", "test_upper", "test_xfail", "test_missing"])
def test_any_nonpass_of_a_required_node_fails(proj, node):
    code, out = _run(proj, ["test_x.py::test_ok", f"test_x.py::{node}"])
    assert code == 1, out
    assert "PASS test_x.py::test_ok" in out and f"NOT PASSED test_x.py::{node}" in out, out
    assert "required solver tests passed: 1/2" in out, out


def test_deselecting_a_required_node_fails(proj):
    code, out = _run(proj, ["test_x.py::test_ok", "test_x.py::test_neutral"], args=["-k", "test_ok"])
    assert code == 1 and "NOT PASSED test_x.py::test_neutral" in out, out


def test_required_mode_runs_only_the_required_nodes(proj):
    code, out = _run(proj, ["test_x.py::test_ok"])
    assert code == 0 and "not required" not in out and "1 passed" in out, out


def test_ordinary_mode_still_skips(proj):
    code, out = _run(proj, ["test_x.py::test_ok", "test_x.py::test_neutral"], require="0")
    assert code == 0 and "1 passed, 4 skipped, 1 xfailed" in out, out


@pytest.mark.parametrize("bad", [[], ["test_x.py::test_ok", "test_x.py::test_ok"]])
def test_empty_or_duplicate_list_is_a_config_error(proj, bad):
    code, out = _run(proj, bad)
    assert code != 0 and "REQUIRED_SOLVER_TESTS" in out, out


@pytest.mark.parametrize("override", ["tests/test_setup.py::test_shoaling_analytic_matches_linear_theory",
                                      "tests/test_x.py::nope", ",", ""])
def test_production_list_ignores_env_overrides(override):
    """The real hook, a solver-free selection and a misleading override: still 0/3, exit 1."""
    env = _env("1")
    env.update(SWANAGENT_REQUIRED_TESTS=override, SWANAGENT_SKIP_SWAN="1",
               PYTHONPATH=str(REPO / "src") + os.pathsep + env.get("PYTHONPATH", ""))
    p = subprocess.run([sys.executable, "-m", "pytest", "-q", "-rs", "-p", "no:cacheprovider",
                        "tests/test_setup.py::test_shoaling_analytic_matches_linear_theory"],
                       cwd=REPO, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    assert p.returncode == 1, p.stdout
    assert "required solver tests passed: 0/3" in p.stdout, p.stdout
    for n in ("test_sloping_beach_breaks", "test_constant_depth_keeps_hs", "test_shoaling_benchmark_runs"):
        assert f"NOT PASSED tests/" in p.stdout and n in p.stdout, p.stdout
