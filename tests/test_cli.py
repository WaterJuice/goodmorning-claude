# ----------------------------------------------------------------------------------------
#   test_cli.py
#   -----------
#
#   Smoke tests for CLI subcommand handlers. The scheduler module is monkeypatched so
#   no real launchctl calls or plist reads happen.
#
#   (c) 2026 WaterJuice — Released under the Unlicense; see LICENSE.
#
#   Version History
#   ---------------
#   Apr 2026 - Created
#   Jun 2026 - Cover multiple-time install and status output
# ----------------------------------------------------------------------------------------

# ----------------------------------------------------------------------------------------
#   Imports
# ----------------------------------------------------------------------------------------

import argparse
import subprocess
import pytest
from goodmorning_claude import cli
from goodmorning_claude import log as glog
from goodmorning_claude import scheduler

# ----------------------------------------------------------------------------------------
#   Tests
# ----------------------------------------------------------------------------------------


# ----------------------------------------------------------------------------------------
def test_install_defaults_to_three_times(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    captured_times: list[tuple[int, int]] = []

    def _fake_install(times: list[tuple[int, int]]) -> tuple[bool, str]:
        captured_times.extend(times)
        return True, "ok"

    monkeypatch.setattr(scheduler, "install", _fake_install)
    args = cli._create_parser().parse_args(["install"])
    rc = cli._cmd_install(args)
    out = capsys.readouterr().out
    assert rc == 0
    assert captured_times == [(7, 5), (12, 10), (17, 15)]
    assert "07:05, 12:10, 17:15" in out


# ----------------------------------------------------------------------------------------
def test_install_accepts_multiple_times_sorted_and_deduped(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    captured_times: list[tuple[int, int]] = []

    def _fake_install(times: list[tuple[int, int]]) -> tuple[bool, str]:
        captured_times.extend(times)
        return True, "ok"

    monkeypatch.setattr(scheduler, "install", _fake_install)
    args = cli._create_parser().parse_args(
        ["install", "--time", "17:05", "07:05", "07:05"]
    )
    rc = cli._cmd_install(args)
    out = capsys.readouterr().out
    assert rc == 0
    assert captured_times == [(7, 5), (17, 5)]
    assert "07:05, 17:05" in out


# ----------------------------------------------------------------------------------------
def test_status_shows_multiple_times(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(
        scheduler,
        "status",
        lambda: scheduler.Status(
            installed=True,
            loaded=True,
            times=((7, 5), (12, 10), (17, 15)),
            claude_bin=None,
        ),
    )
    rc = cli._cmd_status(argparse.Namespace())
    out = capsys.readouterr().out
    assert rc == 0
    assert "fires daily at 07:05, 12:10, 17:15" in out


# ----------------------------------------------------------------------------------------
def test_status_not_installed(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(
        scheduler,
        "status",
        lambda: scheduler.Status(
            installed=False, loaded=False, times=(), claude_bin=None
        ),
    )
    rc = cli._cmd_status(argparse.Namespace())
    out = capsys.readouterr().out
    assert rc == 0
    assert "Not installed" in out


# ----------------------------------------------------------------------------------------
def test_status_warns_and_fails_when_plist_present_but_not_loaded(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    # The schedule cannot fire, so status must not imply that it will.
    monkeypatch.setattr(
        scheduler,
        "status",
        lambda: scheduler.Status(
            installed=True, loaded=False, times=((7, 5),), claude_bin=None
        ),
    )
    rc = cli._cmd_status(argparse.Namespace())
    captured = capsys.readouterr()
    assert rc == 1
    assert "will NOT fire" in captured.err
    assert "install" in captured.err


# ----------------------------------------------------------------------------------------
def test_status_installed_with_pinned_claude(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(
        scheduler,
        "status",
        lambda: scheduler.Status(
            installed=True,
            loaded=True,
            times=((7, 5),),
            claude_bin="/opt/homebrew/bin/claude",
        ),
    )
    rc = cli._cmd_status(argparse.Namespace())
    out = capsys.readouterr().out
    assert rc == 0
    assert "fires daily at 07:05" in out
    assert "/opt/homebrew/bin/claude" in out


# ----------------------------------------------------------------------------------------
def test_status_installed_without_pinned_claude(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(
        scheduler,
        "status",
        lambda: scheduler.Status(
            installed=True, loaded=True, times=((7, 5),), claude_bin=None
        ),
    )
    rc = cli._cmd_status(argparse.Namespace())
    out = capsys.readouterr().out
    assert rc == 0
    assert "fires daily at 07:05" in out
    assert "Claude binary" not in out


# ----------------------------------------------------------------------------------------
def test_run_prints_feedback_on_success(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(cli.shutil, "which", lambda _name: "/fake/claude")
    monkeypatch.delenv(scheduler.CLAUDE_BIN_ENV, raising=False)
    monkeypatch.setattr(
        cli.subprocess,
        "run",
        lambda *_a, **_kw: subprocess.CompletedProcess(
            args=[], returncode=0, stdout="ok\n", stderr=""
        ),
    )

    rc = cli._cmd_run(argparse.Namespace())
    captured = capsys.readouterr()
    assert rc == 0
    assert "Pinging Claude via /fake/claude" in captured.out
    assert "Ping succeeded" in captured.out


# ----------------------------------------------------------------------------------------
def test_run_uses_pinned_binary_from_env(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv(scheduler.CLAUDE_BIN_ENV, "/pinned/claude")
    monkeypatch.setattr(cli.shutil, "which", lambda _name: "/should/not/be/used")
    monkeypatch.setattr(
        cli.subprocess,
        "run",
        lambda *_a, **_kw: subprocess.CompletedProcess(
            args=[], returncode=0, stdout="", stderr=""
        ),
    )

    rc = cli._cmd_run(argparse.Namespace())
    out = capsys.readouterr().out
    assert rc == 0
    assert "/pinned/claude" in out
    assert "/should/not/be/used" not in out


# ----------------------------------------------------------------------------------------
def test_run_reports_failure_with_elapsed(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(cli.shutil, "which", lambda _name: "/fake/claude")
    monkeypatch.delenv(scheduler.CLAUDE_BIN_ENV, raising=False)
    monkeypatch.setattr(
        cli.subprocess,
        "run",
        lambda *_a, **_kw: subprocess.CompletedProcess(
            args=[], returncode=2, stdout="", stderr="bad token"
        ),
    )

    rc = cli._cmd_run(argparse.Namespace())
    err = capsys.readouterr().err
    assert rc == 2
    assert "Ping failed" in err
    assert "bad token" in err


# ----------------------------------------------------------------------------------------
def test_verbose_flag_emits_vlog_to_stderr(
    capsys: pytest.CaptureFixture[str],
) -> None:
    glog.set_verbose(True)
    glog.vlog("hello")
    captured = capsys.readouterr()
    assert "[goodmorning-claude] hello" in captured.err

    glog.set_verbose(False)
    glog.vlog("silent")
    captured = capsys.readouterr()
    assert captured.err == ""


# ----------------------------------------------------------------------------------------
def test_run_reports_timeout_with_elapsed(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(cli.shutil, "which", lambda _name: "/fake/claude")
    monkeypatch.delenv(scheduler.CLAUDE_BIN_ENV, raising=False)

    def _raise_timeout(*_a: object, **_kw: object) -> subprocess.CompletedProcess[str]:
        raise subprocess.TimeoutExpired(cmd="claude", timeout=120)

    monkeypatch.setattr(cli.subprocess, "run", _raise_timeout)

    rc = cli._cmd_run(argparse.Namespace())
    err = capsys.readouterr().err
    assert rc == 1
    assert "Ping timed out" in err
    assert "limit 120s" in err


# ----------------------------------------------------------------------------------------
def test_run_errors_when_claude_not_found(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.delenv(scheduler.CLAUDE_BIN_ENV, raising=False)
    monkeypatch.setattr(cli.shutil, "which", lambda _name: None)

    rc = cli._cmd_run(argparse.Namespace())
    err = capsys.readouterr().err
    assert rc == 1
    assert "not found on PATH" in err


# ----------------------------------------------------------------------------------------
def test_run_trims_the_log_before_printing(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    calls: list[bool] = []
    monkeypatch.setattr(scheduler, "trim_log", lambda: calls.append(True))
    monkeypatch.setattr(cli.shutil, "which", lambda _name: "/fake/claude")
    monkeypatch.delenv(scheduler.CLAUDE_BIN_ENV, raising=False)
    monkeypatch.setattr(
        cli.subprocess,
        "run",
        lambda *_a, **_kw: subprocess.CompletedProcess(
            args=[], returncode=0, stdout="", stderr=""
        ),
    )

    rc = cli._cmd_run(argparse.Namespace())
    capsys.readouterr()
    assert rc == 0
    assert calls == [True]


# ----------------------------------------------------------------------------------------
@pytest.mark.parametrize(
    "argv",
    [
        ["-v", "install"],
        ["install", "-v"],
        ["--verbose", "install"],
        ["install", "--verbose"],
    ],
)
def test_verbose_flag_accepted_in_both_positions(argv: list[str]) -> None:
    parser = cli._create_parser()
    args = parser.parse_args(argv)
    assert args.verbose is True
    assert args.command == "install"


# ----------------------------------------------------------------------------------------
def test_license_is_parsed_not_scanned_from_argv(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(cli.sys, "argv", ["goodmorning-claude", "--license"])
    rc = cli._main_inner()
    out = capsys.readouterr().out
    assert rc == 0
    assert "Unlicense" in out


# ----------------------------------------------------------------------------------------
def test_bare_command_does_not_trigger_license(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    # `--license` used to be matched by scanning sys.argv, so any argument that merely
    # looked like the flag would print the licence instead of running the command.
    monkeypatch.setattr(cli.sys, "argv", ["goodmorning-claude"])
    rc = cli._main_inner()
    out = capsys.readouterr().out
    assert rc == 1
    assert "Unlicense" not in out
    assert "usage:" in out
