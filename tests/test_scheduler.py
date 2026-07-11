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
    monkeypatch.setattr(scheduler, "is_loaded", lambda: True)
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
    assert scheduler.status().times == ((7, 5), (12, 5), (17, 5))


# ----------------------------------------------------------------------------------------
def test_extract_times_reads_legacy_single_dict(isolated_scheduler: Path) -> None:
    # Plists written by older versions stored a single dict, not an array.
    legacy = {
        "Label": scheduler.LABEL,
        "StartCalendarInterval": {"Hour": 8, "Minute": 15},
    }
    with isolated_scheduler.open("wb") as f:
        plistlib.dump(legacy, f)
    assert scheduler.status().times == ((8, 15),)


# ----------------------------------------------------------------------------------------
def test_round_trip_status_reads_back_install_time(isolated_scheduler: Path) -> None:
    assert not scheduler.status().installed
    assert scheduler.status().times == ()

    ok, _ = scheduler.install([(9, 30)])
    assert ok
    assert scheduler.status().installed
    assert scheduler.status().times == ((9, 30),)

    ok, _ = scheduler.uninstall()
    assert ok
    assert not scheduler.status().installed
    assert scheduler.status().times == ()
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
    assert scheduler.status().claude_bin == str(fake_claude)


# ----------------------------------------------------------------------------------------
def test_install_pins_the_symlink_not_the_versioned_target(
    isolated_scheduler: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # Claude Code installs `claude` as a stable symlink into a versioned directory and
    # retargets it on every self-update. Pinning the resolved target would leave the
    # schedule pointing at a version that the next update deletes.
    versioned = tmp_path / "versions" / "2.1.110"
    versioned.parent.mkdir(parents=True)
    versioned.write_text("#!/bin/sh\n")
    versioned.chmod(0o755)
    symlink = tmp_path / "bin" / "claude"
    symlink.parent.mkdir(parents=True)
    symlink.symlink_to(versioned)

    monkeypatch.setattr(
        scheduler.shutil,
        "which",
        lambda name: str(symlink) if name == "claude" else None,
    )

    ok, _msg = scheduler.install([(7, 5)])
    assert ok
    pinned = scheduler.status().claude_bin
    assert pinned == str(symlink)
    assert pinned != str(versioned)


# ----------------------------------------------------------------------------------------
def test_install_warns_when_claude_missing(
    isolated_scheduler: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(scheduler.shutil, "which", lambda _name: None)

    ok, msg = scheduler.install([(7, 5)])
    assert ok
    assert "Warning" in msg
    assert scheduler.status().claude_bin is None


# ----------------------------------------------------------------------------------------
def test_uninstall_when_nothing_installed(isolated_scheduler: Path) -> None:
    ok, msg = scheduler.uninstall()
    assert ok
    assert "No launchd agent" in msg
    assert not isolated_scheduler.exists()


# ----------------------------------------------------------------------------------------
def test_install_rolls_back_plist_when_bootstrap_fails(
    isolated_scheduler: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(scheduler, "_bootstrap", lambda: (False, "boom"))

    ok, msg = scheduler.install([(7, 5)])
    assert not ok
    assert "Failed to load" in msg
    assert "boom" in msg
    # The plist must NOT survive a failed load: a plist on disk is what `status` reads
    # to say "installed", and an unloaded agent never fires.
    assert not isolated_scheduler.exists()
    assert not scheduler.status().installed


# ----------------------------------------------------------------------------------------
def test_status_snapshot_single_read(
    isolated_scheduler: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(scheduler.shutil, "which", lambda _name: None)

    empty = scheduler.status()
    assert empty == scheduler.Status(
        installed=False,
        loaded=False,
        times=(),
        claude_bin=None,
        program=None,
        # Vacuously true: there is no recorded path, so there is no broken one.
        program_exists=True,
        claude_bin_exists=True,
    )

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
        loaded=True,
        times=((8, 15),),
        claude_bin=str(fake_claude),
        # _run_argv is stubbed by the fixture to a path that does not exist on disk.
        program="/fake/goodmorning-claude",
        program_exists=False,
        claude_bin_exists=True,
    )


# ----------------------------------------------------------------------------------------
def test_status_detects_a_scheduled_executable_that_no_longer_exists(
    isolated_scheduler: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # The state a `uv tool upgrade` leaves behind: launchd still has the job registered,
    # but the program it would spawn is gone. `loaded` alone cannot see this.
    real_exe = tmp_path / "goodmorning-claude"
    real_exe.write_text("#!/bin/sh\n")
    monkeypatch.setattr(scheduler, "_run_argv", lambda: [str(real_exe), "run"])
    monkeypatch.setattr(scheduler.shutil, "which", lambda _name: None)
    # pytest's tmp_path lives inside the system temp dir, which install would otherwise
    # (correctly) refuse as ephemeral.
    monkeypatch.setattr(scheduler.tempfile, "gettempdir", lambda: str(tmp_path / "tmp"))

    scheduler.install([(7, 5)])
    assert scheduler.status().program_exists is True

    real_exe.unlink()
    snap = scheduler.status()
    assert snap.loaded is True
    assert snap.program == str(real_exe)
    assert snap.program_exists is False


# ----------------------------------------------------------------------------------------
def test_status_detects_a_stale_claude_pin(
    isolated_scheduler: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    fake_claude = tmp_path / "claude"
    fake_claude.write_text("#!/bin/sh\n")
    monkeypatch.setattr(
        scheduler.shutil,
        "which",
        lambda name: str(fake_claude) if name == "claude" else None,
    )

    scheduler.install([(7, 5)])
    assert scheduler.status().claude_bin_exists is True

    fake_claude.unlink()
    assert scheduler.status().claude_bin_exists is False


# ----------------------------------------------------------------------------------------
def test_resolve_claude_bin_falls_back_when_the_pin_is_dead(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # An old plist (or a Claude self-update) can leave a pin pointing at a deleted
    # versioned binary. A PATH lookup is far likelier to work than the dead path.
    on_path = tmp_path / "claude"
    on_path.write_text("#!/bin/sh\n")
    monkeypatch.setenv(scheduler.CLAUDE_BIN_ENV, str(tmp_path / "versions" / "gone"))
    monkeypatch.setattr(scheduler.shutil, "which", lambda _name: str(on_path))

    assert scheduler.resolve_claude_bin() == str(on_path)


# ----------------------------------------------------------------------------------------
def test_resolve_claude_bin_prefers_a_live_pin(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    pinned = tmp_path / "pinned-claude"
    pinned.write_text("#!/bin/sh\n")
    monkeypatch.setenv(scheduler.CLAUDE_BIN_ENV, str(pinned))
    monkeypatch.setattr(scheduler.shutil, "which", lambda _name: "/should/not/be/used")

    assert scheduler.resolve_claude_bin() == str(pinned)


# ----------------------------------------------------------------------------------------
def test_status_reports_plist_present_but_not_loaded(
    isolated_scheduler: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The dangerous state: launchd was booted out (or never took the plist), so the
    # schedule will never fire even though the file is right there on disk.
    scheduler.install([(7, 5)])
    monkeypatch.setattr(scheduler, "is_loaded", lambda: False)

    snap = scheduler.status()
    assert snap.installed is True
    assert snap.loaded is False


# ----------------------------------------------------------------------------------------
def test_status_does_not_query_launchd_when_not_installed(
    isolated_scheduler: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def _explode() -> bool:
        raise AssertionError("is_loaded() must not run without a plist")

    monkeypatch.setattr(scheduler, "is_loaded", _explode)
    assert scheduler.status().loaded is False


# ----------------------------------------------------------------------------------------
def test_uninstall_boots_out_even_when_plist_missing(
    isolated_scheduler: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Plist deleted by hand while the agent stayed loaded: uninstall must still boot it
    # out, or the schedule keeps firing with no way to stop it.
    booted: list[bool] = []
    monkeypatch.setattr(scheduler, "_bootout_quiet", lambda: booted.append(True))

    ok, msg = scheduler.uninstall()
    assert ok
    assert "No launchd agent" in msg
    assert booted == [True]


# ----------------------------------------------------------------------------------------
def test_extract_times_rejects_out_of_range_entries(isolated_scheduler: Path) -> None:
    hand_edited = {
        "Label": scheduler.LABEL,
        "StartCalendarInterval": [
            {"Hour": 99, "Minute": 0},
            {"Hour": 8, "Minute": 15},
            {"Hour": 7, "Minute": 60},
        ],
    }
    with isolated_scheduler.open("wb") as f:
        plistlib.dump(hand_edited, f)
    assert scheduler.status().times == ((8, 15),)


# ----------------------------------------------------------------------------------------
def test_install_refuses_ephemeral_uv_cache_executable(
    isolated_scheduler: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # Simulate `uvx goodmorning-claude install`: the console script resolves into uv's
    # prunable cache, so the plist would bake in a path that can vanish.
    cache_root = tmp_path / "uv-cache"
    exe = cache_root / "archive-v0" / "abc123" / "bin" / "goodmorning-claude"
    exe.parent.mkdir(parents=True)
    exe.write_text("#!/bin/sh\n")
    monkeypatch.setenv("UV_CACHE_DIR", str(cache_root))
    monkeypatch.setattr(scheduler, "_run_argv", lambda: [str(exe), "run"])
    # Neutralise the temp-dir rule so this test can only pass via the uv-cache rule.
    monkeypatch.setattr(scheduler.tempfile, "gettempdir", lambda: str(tmp_path / "tmp"))

    ok, msg = scheduler.install([(7, 5)])
    assert not ok
    assert "Refusing to install" in msg
    assert "uv's cache" in msg
    assert "uv tool install" in msg
    # Nothing may be written when we refuse.
    assert not isolated_scheduler.exists()


# ----------------------------------------------------------------------------------------
def test_install_refuses_executable_in_temp_dir(
    isolated_scheduler: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    temp_root = tmp_path / "tmp"
    exe = temp_root / "bin" / "goodmorning-claude"
    exe.parent.mkdir(parents=True)
    exe.write_text("#!/bin/sh\n")
    monkeypatch.setenv("UV_CACHE_DIR", str(tmp_path / "uv-cache"))
    monkeypatch.setattr(scheduler.tempfile, "gettempdir", lambda: str(temp_root))
    monkeypatch.setattr(scheduler, "_run_argv", lambda: [str(exe), "run"])

    ok, msg = scheduler.install([(7, 5)])
    assert not ok
    assert "a temporary directory" in msg
    assert not isolated_scheduler.exists()


# ----------------------------------------------------------------------------------------
def test_install_allows_persistent_executable(
    isolated_scheduler: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("UV_CACHE_DIR", str(tmp_path / "uv-cache"))
    persistent = tmp_path / "tools" / "bin" / "goodmorning-claude"
    persistent.parent.mkdir(parents=True)
    persistent.write_text("#!/bin/sh\n")
    monkeypatch.setattr(scheduler, "_run_argv", lambda: [str(persistent), "run"])
    # pytest's tmp_path is itself inside the system temp dir, so point the temp-dir rule
    # elsewhere — otherwise this "persistent" binary would (correctly) look ephemeral.
    monkeypatch.setattr(scheduler.tempfile, "gettempdir", lambda: str(tmp_path / "tmp"))

    ok, _msg = scheduler.install([(7, 5)])
    assert ok
    assert isolated_scheduler.exists()


# ----------------------------------------------------------------------------------------
def test_trim_log_rolls_over_when_oversized(
    isolated_scheduler: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # _LOG_PATH is already redirected into tmp by the conftest autouse fixture.
    log_path = scheduler._LOG_PATH
    log_path.parent.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(scheduler, "_LOG_MAX_BYTES", 100)

    log_path.write_text("x" * 500)
    scheduler.trim_log()

    assert not log_path.exists()
    assert log_path.with_name(log_path.name + ".1").read_text() == "x" * 500


# ----------------------------------------------------------------------------------------
def test_trim_log_leaves_small_log_alone(
    isolated_scheduler: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    log_path = scheduler._LOG_PATH
    log_path.parent.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(scheduler, "_LOG_MAX_BYTES", 100)

    log_path.write_text("small")
    scheduler.trim_log()

    assert log_path.read_text() == "small"
    assert not log_path.with_name(log_path.name + ".1").exists()


# ----------------------------------------------------------------------------------------
def test_trim_log_is_a_noop_when_log_absent(isolated_scheduler: Path) -> None:
    # The log path exists only as a path; its parent directory was never created.
    assert not scheduler._LOG_PATH.exists()
    scheduler.trim_log()  # must not raise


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
