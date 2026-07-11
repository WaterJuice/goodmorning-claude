# ----------------------------------------------------------------------------------------
#   conftest.py
#   -----------
#
#   Shared pytest fixtures. Resets the module-level verbose flag between tests so it
#   cannot leak from one test into another.
#
#   (c) 2026 WaterJuice — Released under the Unlicense; see LICENSE.
#
#   Version History
#   ---------------
#   Apr 2026 - Created
#   Jul 2026 - Keep the real launchd log out of reach of the tests
# ----------------------------------------------------------------------------------------

# ----------------------------------------------------------------------------------------
#   Imports
# ----------------------------------------------------------------------------------------

from pathlib import Path
import pytest
from goodmorning_claude import log as glog
from goodmorning_claude import scheduler

# ----------------------------------------------------------------------------------------
#   Fixtures
# ----------------------------------------------------------------------------------------


# ----------------------------------------------------------------------------------------
@pytest.fixture(autouse=True)
def _reset_verbose() -> None:
    """Reset the module-level verbose flag before every test."""
    glog.set_verbose(False)


# ----------------------------------------------------------------------------------------
@pytest.fixture(autouse=True)
def _isolate_log_path(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Point the log at tmp for every test.

    `run` trims the log, and the real one lives in the developer's own ~/Library/Logs.
    A test run must never be able to roll it over.
    """
    monkeypatch.setattr(scheduler, "_LOG_PATH", tmp_path / "logs" / "out.log")
