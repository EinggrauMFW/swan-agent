"""With SWANAGENT_REQUIRE_SWAN=1 (the solver CI job), a test that skips for want of SWAN fails."""
import os

import pytest


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call):
    rep = (yield).get_result()
    if (os.environ.get("SWANAGENT_REQUIRE_SWAN") == "1" and rep.skipped
            and not hasattr(rep, "wasxfail") and "SWAN" in str(rep.longrepr)):
        rep.outcome = "failed"
        rep.longrepr = f"SWANAGENT_REQUIRE_SWAN=1 but test skipped: {rep.longrepr}"
