"""RUN-02: with SWANAGENT_REQUIRE_SWAN=1, every required solver node must pass, whatever the skip reason."""
import os
import shutil
import subprocess
import sys
from pathlib import Path

CASES = '''import pytest
def test_ok(): pass
def test_neutral(): pytest.skip("fixture unavailable")
def test_lower(): pytest.skip("no swan executable")
def test_upper(): pytest.skip("no SWAN executable")
@pytest.mark.xfail(reason="x")
def test_xfail(): assert False
def test_other(): pytest.skip("not required")
'''


def _run(tmp_path, required, require="1"):
    shutil.copy2(Path(__file__).with_name("conftest.py"), tmp_path / "conftest.py")
    (tmp_path / "test_x.py").write_text(CASES, encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if not k.startswith("SWANAGENT_")}
    env.update(SWANAGENT_REQUIRE_SWAN=require, SWANAGENT_REQUIRED_TESTS=",".join(required),
               PYTEST_DISABLE_PLUGIN_AUTOLOAD="1")
    p = subprocess.run([sys.executable, "-m", "pytest", "-q", "-rs", "-p", "no:cacheprovider"],
                       cwd=tmp_path, env=env, capture_output=True, text=True)
    return p.returncode, p.stdout


def test_positive_control_passes(tmp_path):
    code, out = _run(tmp_path, ["test_x.py::test_ok"])
    assert code == 0, out
    assert "required solver tests passed: 1/1" in out


def test_any_nonpass_of_a_required_node_fails(tmp_path):
    for node in ("test_neutral", "test_lower", "test_upper", "test_xfail", "test_missing"):
        code, out = _run(tmp_path, ["test_x.py::test_ok", f"test_x.py::{node}"])
        assert code == 1, (node, out)
        assert f"test_x.py::{node}" in out, (node, out)


def test_required_mode_runs_only_the_required_nodes(tmp_path):
    code, out = _run(tmp_path, ["test_x.py::test_ok"])
    assert "not required" not in out and "1 passed" in out, out


def test_ordinary_mode_still_skips(tmp_path):
    code, out = _run(tmp_path, ["test_x.py::test_ok", "test_x.py::test_neutral"], require="0")
    assert code == 0, out
