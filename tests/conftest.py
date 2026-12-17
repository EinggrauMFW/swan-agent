"""RUN-02 solver gate. With SWANAGENT_REQUIRE_SWAN=1 pytest runs only REQUIRED_SOLVER_TESTS and
fails unless every one of them has a passing call: a skip (any reason), xfail, missing node or
deselection fails the run. This list is the only copy and nothing at run time can replace it;
the CI `solver` job just runs `pytest`. tests/test_require_swan.py edits a copy of this file."""
import os

import pytest

REQUIRED_SOLVER_TESTS = [
    "tests/test_swanagent.py::test_sloping_beach_breaks",
    "tests/test_swanagent.py::test_constant_depth_keeps_hs",
    "tests/test_setup.py::test_shoaling_benchmark_runs",
]
_passed = set()


def _on():
    return os.environ.get("SWANAGENT_REQUIRE_SWAN") == "1"


def pytest_configure(config):
    if _on() and (not REQUIRED_SOLVER_TESTS
                  or len(set(REQUIRED_SOLVER_TESTS)) != len(REQUIRED_SOLVER_TESTS)):
        raise pytest.UsageError(f"REQUIRED_SOLVER_TESTS is empty or has duplicates: {REQUIRED_SOLVER_TESTS}")


def pytest_collection_modifyitems(config, items):
    if not _on():
        return
    want = set(REQUIRED_SOLVER_TESTS)
    keep = [i for i in items if i.nodeid in want]
    config.hook.pytest_deselected(items=[i for i in items if i.nodeid not in want])
    items[:] = keep


def pytest_runtest_logreport(report):
    if _on() and report.when == "call" and report.passed and not hasattr(report, "wasxfail"):
        _passed.add(report.nodeid)


def pytest_terminal_summary(terminalreporter):
    if not _on():
        return
    try:
        from swanagent.paths import swan_exe
        from swanagent.setup import VERSION
        terminalreporter.write_line(f"SWAN executable: {swan_exe()} (expected {VERSION})")
    except Exception as e:                                   # noqa: BLE001  identity is a log line
        terminalreporter.write_line(f"SWAN executable: not found ({e})")
    req = REQUIRED_SOLVER_TESTS
    terminalreporter.write_line(f"required solver tests passed: {len(_passed & set(req))}/{len(req)}")
    for n in req:
        terminalreporter.write_line(f"  {'PASS' if n in _passed else 'NOT PASSED'} {n}")


def pytest_sessionfinish(session, exitstatus):
    if _on() and not set(REQUIRED_SOLVER_TESTS) <= _passed:
        session.exitstatus = pytest.ExitCode.TESTS_FAILED
