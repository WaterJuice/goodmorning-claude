# ----------------------------------------------------------------------------------------
#   test_scheduler.py
#   -----------------
#
#   Round-trip tests for the launchd scheduler. The launchctl bootstrap/bootout calls
#   are stubbed so the tests never touch the real LaunchAgent registry.
#
#   (c) 2026 WaterJuice — Released under the Unlicense; see LICENSE.
#
#   Version History
#   ---------------
#   Apr 2026 - Created
#   Jun 2026 - Cover multiple fire times and legacy single-dict plists
# ----------------------------------------------------------------------------------------

# ----------------------------------------------------------------------------------------
#   Imports
# ----------------------------------------------------------------------------------------

import plistlib
from pathlib import Path
import pytest
from goodmorning_claude import scheduler

# ----------------------------------------------------------------------------------------
#   Fixtures
# ----------------------------------------------------------------------------------------


# ----------------------------------------------------------------------------------------
@pytest.fixture
def isolated_scheduler(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Redirect plist + log paths into tmp and stub launchctl calls.

    Returns the redirected plist path so tests can inspect it directly.
    """
    plist_path = tmp_path / "agent.plist"
    log_dir = tmp_path / "logs"
    monkeypatch.setattr(scheduler, "_PLIST_PATH", plist_path)
    monkeypatch.setattr(scheduler, "_LOG_DIR", log_dir)
    monkeypatch.setattr(scheduler, "_LOG_PATH", log_dir / "out.log")
    monkeypatch.setattr(scheduler, "_bootstrap", lambda: (True, ""))
    monkeypatch.setattr(scheduler, "_bootout_quiet", lambda: None)
    monkeypatch.setattr(
        scheduler, "_run_argv", lambda: ["/fake/goodmorning-claude", "run"]
    )
    return plist_path


# ----------------------------------------------------------------------------------------
#   Tests
# ----------------------------------------------------------------------------------------


# ----------------------------------------------------------------------------------------
def test_install_writes_plist_with_calendar_interval(isolated_scheduler: Path) -> None:
    ok, _msg = scheduler.install([(7, 5)])
    assert ok
    assert isolated_scheduler.exists()
    with isolated_scheduler.open("rb") as f:
        data = plistlib.load(f)
    assert data["Label"] == scheduler.LABEL
    assert data["StartCalendarInterval"] == [{"Hour": 7, "Minute": 5}]
    assert data["RunAtLoad"] is False


# ----------------------------------------------------------------------------------------
def test_install_writes_multiple_calendar_intervals(isolated_scheduler: Path) -> None:
    # Out-of-order with a duplicate: install should sort and de-duplicate.
    ok, _msg = scheduler.install([(17, 5), (7, 5), (12, 5), (7, 5)])
    assert ok
    with isolated_scheduler.open("rb") as f:
        data = plistlib.load(f)
    assert data["StartCalendarInterval"] == [
        {"Hour": 7, "Minute": 5},
        {"Hour": 12, "Minute": 5},
        {"Hour": 17, "Minute": 5},
    ]
    assert scheduler.scheduled_times() == ((7, 5), (12, 5), (17, 5))


# ----------------------------------------------------------------------------------------
def test_extract_times_reads_legacy_single_dict(isolated_scheduler: Path) -> None:
    # Plists written by older versions stored a single dict, not an array.
    legacy = {
        "Label": scheduler.LABEL,
        "StartCalendarInterval": {"Hour": 8, "Minute": 15},
    }
    with isolated_scheduler.open("wb") as f:
        plistlib.dump(legacy, f)
    assert scheduler.scheduled_times() == ((8, 15),)


# ----------------------------------------------------------------------------------------
def test_round_trip_status_reads_back_install_time(isolated_scheduler: Path) -> None:
    assert not scheduler.is_installed()
    assert scheduler.scheduled_times() == ()

    ok, _ = scheduler.install([(9, 30)])
    assert ok
    assert scheduler.is_installed()
    assert scheduler.scheduled_times() == ((9, 30),)

    ok, _ = scheduler.uninstall()
    assert ok
    assert not scheduler.is_installed()
    assert scheduler.scheduled_times() == ()
    assert not isolated_scheduler.exists()


# ----------------------------------------------------------------------------------------
def test_install_pins_claude_when_on_path(
    isolated_scheduler: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    fake_claude = tmp_path / "claude"
    fake_claude.write_text("#!/bin/sh\n")
    fake_claude.chmod(0o755)
    monkeypatch.setattr(
        scheduler.shutil,
        "which",
        lambda name: str(fake_claude) if name == "claude" else None,
    )

    ok, msg = scheduler.install([(7, 5)])
    assert ok
    assert "Resolved claude" in msg
    assert scheduler.installed_claude_bin() == str(fake_claude.resolve())


# ----------------------------------------------------------------------------------------
def test_install_warns_when_claude_missing(
    isolated_scheduler: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(scheduler.shutil, "which", lambda _name: None)

    ok, msg = scheduler.install([(7, 5)])
    assert ok
    assert "Warning" in msg
    assert scheduler.installed_claude_bin() is None


# ----------------------------------------------------------------------------------------
def test_uninstall_when_nothing_installed(isolated_scheduler: Path) -> None:
    ok, msg = scheduler.uninstall()
    assert ok
    assert "No launchd agent" in msg
    assert not isolated_scheduler.exists()


# ----------------------------------------------------------------------------------------
def test_install_surfaces_bootstrap_failure(
    isolated_scheduler: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(scheduler, "_bootstrap", lambda: (False, "boom"))

    ok, msg = scheduler.install([(7, 5)])
    assert not ok
    assert "failed to load" in msg
    assert "boom" in msg
    assert isolated_scheduler.exists()


# ----------------------------------------------------------------------------------------
def test_status_snapshot_single_read(
    isolated_scheduler: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(scheduler.shutil, "which", lambda _name: None)

    empty = scheduler.status()
    assert empty == scheduler.Status(installed=False, times=(), claude_bin=None)

    fake_claude = tmp_path / "claude"
    fake_claude.write_text("#!/bin/sh\n")
    fake_claude.chmod(0o755)
    monkeypatch.setattr(
        scheduler.shutil,
        "which",
        lambda name: str(fake_claude) if name == "claude" else None,
    )

    scheduler.install([(8, 15)])
    snap = scheduler.status()
    assert snap == scheduler.Status(
        installed=True,
        times=((8, 15),),
        claude_bin=str(fake_claude.resolve()),
    )


# ----------------------------------------------------------------------------------------
def test_run_argv_prefers_console_script(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    fake_script = tmp_path / "goodmorning-claude"
    fake_script.write_text("#!/bin/sh\n")
    fake_script.chmod(0o755)
    monkeypatch.setattr(
        scheduler.shutil,
        "which",
        lambda name: str(fake_script) if name == "goodmorning-claude" else None,
    )
    assert scheduler._run_argv() == [str(fake_script), "run"]


# ----------------------------------------------------------------------------------------
def test_run_argv_falls_back_to_python_module(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(scheduler.shutil, "which", lambda _name: None)
    argv = scheduler._run_argv()
    assert argv[1:] == ["-m", "goodmorning_claude", "run"]
