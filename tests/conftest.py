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
#   Jul 2026 - Shared stubs for the claude ping and for Status snapshots
# ----------------------------------------------------------------------------------------

# ----------------------------------------------------------------------------------------
#   Imports
# ----------------------------------------------------------------------------------------

import subprocess
from collections.abc import Callable
from pathlib import Path
import pytest
from goodmorning_claude import cli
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


# ----------------------------------------------------------------------------------------
@pytest.fixture
def stub_claude(
    monkeypatch: pytest.MonkeyPatch,
) -> Callable[..., None]:
    """Return a factory that makes `run` find a fake `claude` and get a canned result.

    Every `_cmd_run` test needs the same three stubs; forgetting the env one in
    particular would make a test pass on CI and fail for anyone with
    GOODMORNING_CLAUDE_BIN exported.
    """

    def _stub(returncode: int = 0, stdout: str = "", stderr: str = "") -> None:
        # Resolution lives in scheduler.resolve_claude_bin; the ping itself in cli.
        monkeypatch.delenv(scheduler.CLAUDE_BIN_ENV, raising=False)
        monkeypatch.setattr(scheduler.shutil, "which", lambda _name: "/fake/claude")
        monkeypatch.setattr(
            cli.subprocess,
            "run",
            lambda *_a, **_kw: subprocess.CompletedProcess(
                args=[], returncode=returncode, stdout=stdout, stderr=stderr
            ),
        )

    return _stub


# ----------------------------------------------------------------------------------------
@pytest.fixture
def stub_status(monkeypatch: pytest.MonkeyPatch) -> Callable[..., None]:
    """Return a factory that pins `scheduler.status()` to a snapshot.

    Defaults describe a healthy schedule, so each test names only the field it is
    actually about — and a new Status field costs one line here rather than one per test.
    """

    def _stub(
        installed: bool = True,
        loaded: bool = True,
        times: tuple[tuple[int, int], ...] = ((7, 5),),
        claude_bin: str | None = None,
        program: str | None = "/usr/local/bin/goodmorning-claude",
        program_exists: bool = True,
        claude_bin_exists: bool = True,
    ) -> None:
        snap = scheduler.Status(
            installed=installed,
            loaded=loaded,
            times=times,
            claude_bin=claude_bin,
            program=program,
            program_exists=program_exists,
            claude_bin_exists=claude_bin_exists,
        )
        monkeypatch.setattr(scheduler, "status", lambda: snap)

    return _stub
