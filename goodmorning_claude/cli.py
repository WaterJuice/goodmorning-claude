# ----------------------------------------------------------------------------------------
#   cli.py
#   ------
#
#   CLI argument parsing and subcommand handlers. Four subcommands: install, uninstall,
#   status, and run. The first three manage the daily launchd schedule; `run` invokes
#   the Claude CLI ping directly.
#
#   (c) 2026 WaterJuice — Released under the Unlicense; see LICENSE.
#
#   Version History
#   ---------------
#   Apr 2026 - Created
#   Jun 2026 - install --time now accepts multiple times (default 07:05 12:05 17:05)
#   Jul 2026 - Default times changed to 07:05 12:10 17:15
#   Jul 2026 - status reports whether launchd actually loaded the agent; run trims the
#              log; --license parsed by argparse rather than scanned from argv
# ----------------------------------------------------------------------------------------

# ----------------------------------------------------------------------------------------
#   Imports
# ----------------------------------------------------------------------------------------

import argparse
import subprocess
import sys
import time
import traceback
from collections.abc import Callable
from . import scheduler
from .log import is_verbose
from .log import set_verbose
from .log import vlog
from .version import VERSION_STR

# ----------------------------------------------------------------------------------------
#   Constants
# ----------------------------------------------------------------------------------------

_PING_PROMPT = "hi"
_CLAUDE_CMD = "claude"
_PING_TIMEOUT = 120

# Default fire times: morning, midday, and late afternoon. Spaced 5h05m apart — just
# over the 5-hour window length, so each ping lands after the previous window has
# closed rather than racing its boundary, and opens a fresh one that carries through.
_DEFAULT_TIMES = ((7, 5), (12, 10), (17, 15))

_CommandHandler = Callable[[argparse.Namespace], int]

_LICENCE_TEXT = """\
goodmorning-claude — Released under the Unlicense (public domain)

This is free and unencumbered software released into the public domain.

Anyone is free to copy, modify, publish, use, compile, sell, or
distribute this software, either in source code form or as a compiled
binary, for any purpose, commercial or non-commercial, and by any
means.

For more information, please refer to <https://unlicense.org/>
"""

# ----------------------------------------------------------------------------------------
#   Argument Parser
# ----------------------------------------------------------------------------------------


# ----------------------------------------------------------------------------------------
def _parse_time(value: str) -> tuple[int, int]:
    """Parse a HH:MM time string and return (hour, minute)."""
    if ":" not in value:
        raise argparse.ArgumentTypeError(f"Expected HH:MM, got '{value}'")
    hh, mm = value.split(":", 1)
    try:
        hour = int(hh)
        minute = int(mm)
    except ValueError:
        raise argparse.ArgumentTypeError(
            f"Expected HH:MM with integer values, got '{value}'"
        ) from None
    if not (0 <= hour <= 23):
        raise argparse.ArgumentTypeError(f"Hour must be 0-23, got {hour}")
    if not (0 <= minute <= 59):
        raise argparse.ArgumentTypeError(f"Minute must be 0-59, got {minute}")
    return (hour, minute)


# ----------------------------------------------------------------------------------------
def _format_times(times: tuple[tuple[int, int], ...] | list[tuple[int, int]]) -> str:
    """Render a sequence of (hour, minute) pairs as 'HH:MM, HH:MM, ...'."""
    return ", ".join(f"{hour:02d}:{minute:02d}" for hour, minute in times)


# ----------------------------------------------------------------------------------------
def _create_parser() -> argparse.ArgumentParser:
    """Build the argument parser with subcommands."""
    # Shared flags that should be accepted both before and after the subcommand
    shared = argparse.ArgumentParser(add_help=False)
    # SUPPRESS so the subparser's "missing" default does not overwrite a True value
    # set by the parent parser (or vice versa). Read with getattr(args, "verbose", False).
    shared.add_argument(
        "--verbose",
        "-v",
        action="store_true",
        default=argparse.SUPPRESS,
        help="Show detailed logs of every action and subprocess call",
    )

    parser = argparse.ArgumentParser(
        prog="goodmorning-claude",
        description=(
            "Schedule a daily morning ping to the Claude CLI to anchor the 5-hour "
            "usage window to a predictable wall-clock time. macOS only."
        ),
        parents=[shared],
    )
    parser.add_argument(
        "--version",
        action="version",
        version=(
            f"goodmorning-claude: {VERSION_STR}\npython: {sys.version.split()[0]}"
        ),
    )
    parser.add_argument(
        "--license",
        action="store_true",
        dest="license",
        help="Show licence information and exit",
    )

    sub = parser.add_subparsers(dest="command", metavar="COMMAND")

    install_cmd = sub.add_parser(
        "install", parents=[shared], help="Install the daily schedule"
    )
    install_cmd.add_argument(
        "--time",
        "-t",
        type=_parse_time,
        nargs="+",
        default=_DEFAULT_TIMES,
        metavar="HH:MM",
        help=(
            "One or more times of day to fire the ping, space-separated "
            "(default: 07:05 12:10 17:15)"
        ),
    )

    sub.add_parser("uninstall", parents=[shared], help="Remove the daily schedule")
    sub.add_parser(
        "status",
        parents=[shared],
        help="Show whether the schedule is installed and at what time",
    )
    sub.add_parser(
        "run",
        parents=[shared],
        help="Run the Claude CLI ping now (used by the scheduler, also manual)",
    )

    return parser


# ----------------------------------------------------------------------------------------
#   Subcommand Handlers
# ----------------------------------------------------------------------------------------


# ----------------------------------------------------------------------------------------
def _cmd_install(args: argparse.Namespace) -> int:
    """Install the daily schedule."""
    # Normalise here too (scheduler.install owns the invariant) so the confirmation
    # message below lists exactly what was written to the plist.
    times: list[tuple[int, int]] = sorted(set(args.time))
    ok, msg = scheduler.install(times)
    if not ok:
        print(msg, file=sys.stderr)
        return 1
    print(msg)
    print(f"Scheduled daily at {_format_times(times)} via launchd.")
    return 0


# ----------------------------------------------------------------------------------------
def _cmd_uninstall(_args: argparse.Namespace) -> int:
    """Remove the daily schedule."""
    ok, msg = scheduler.uninstall()
    if not ok:
        print(msg, file=sys.stderr)
        return 1
    print(msg)
    return 0


# ----------------------------------------------------------------------------------------
def _cmd_status(_args: argparse.Namespace) -> int:
    """Show whether the schedule is installed and whether it can actually fire."""
    snap = scheduler.status()
    if not snap.installed:
        print("Not installed (launchd).")
        return 0

    if not snap.times:
        print("Installed (launchd) — schedule time unknown.")
    else:
        print(f"Installed (launchd) — fires daily at {_format_times(snap.times)}.")
    if snap.claude_bin is not None:
        print(f"Claude binary: {snap.claude_bin}")

    # Keep any warning below the lines it qualifies, even when stdout is a pipe and the
    # two streams would otherwise flush in the wrong order.
    sys.stdout.flush()

    fatal = _fatal_problems(snap)
    if fatal:
        print("\nWARNING: this schedule will NOT fire.", file=sys.stderr)
        for problem in fatal:
            print(f"  - {problem}", file=sys.stderr)
        print("\nRe-run `goodmorning-claude install` to repair it.", file=sys.stderr)
        return 1

    if not snap.claude_bin_exists:
        # Not fatal: `run` falls back to a PATH lookup, which is very likely to work.
        # Still worth saying, because the plist is stale and a reinstall would fix it.
        print(
            f"\nNote: the pinned Claude binary no longer exists ({snap.claude_bin}), so"
            " the ping will fall back to a PATH lookup.\nRe-run `goodmorning-claude"
            " install` to re-pin it.",
            file=sys.stderr,
        )

    return 0


# ----------------------------------------------------------------------------------------
def _fatal_problems(snap: scheduler.Status) -> list[str]:
    """Return every reason the installed schedule cannot fire at all.

    launchd registers a job by absolute path and only discovers the path is dead when it
    tries to spawn it — so a job whose executable was deleted still reports as loaded and
    fails silently at every fire. Stat'ing the recorded path is the only way to catch it,
    and it is what a `uv tool upgrade` or a moved install would otherwise cause.
    """
    problems: list[str] = []
    if not snap.loaded:
        problems.append("launchd has not loaded the plist.")
    if not snap.program_exists:
        problems.append(
            f"the scheduled executable no longer exists: {snap.program}"
            " — was goodmorning-claude upgraded, moved, or uninstalled?"
        )
    return problems


# ----------------------------------------------------------------------------------------
def _cmd_run(_args: argparse.Namespace) -> int:
    """Run the Claude CLI ping now."""
    # Before printing anything: when launchd is our parent, stdout is the log it appends
    # to forever, and nothing else rotates it. Harmless no-op from an ordinary shell.
    scheduler.trim_log()

    claude_bin = scheduler.resolve_claude_bin()
    if claude_bin is None:
        print(
            f"'{_CLAUDE_CMD}' not found on PATH. Install the Claude CLI first.",
            file=sys.stderr,
        )
        return 1

    argv = [claude_bin, "-p", _PING_PROMPT]
    vlog(f"run: exec {argv} (timeout {_PING_TIMEOUT}s)")
    print(f"Pinging Claude via {claude_bin}...")
    started = time.monotonic()
    try:
        result = subprocess.run(  # noqa: S603
            argv,
            timeout=_PING_TIMEOUT,
            capture_output=True,
            text=True,
        )
    except subprocess.TimeoutExpired:
        elapsed = time.monotonic() - started
        print(
            f"Ping timed out after {elapsed:.1f}s (limit {_PING_TIMEOUT}s).",
            file=sys.stderr,
        )
        return 1

    elapsed = time.monotonic() - started
    if result.returncode != 0:
        print(
            f"Ping failed in {elapsed:.1f}s (exit {result.returncode}): "
            f"{result.stderr.strip()}",
            file=sys.stderr,
        )
        return result.returncode

    print(f"Ping succeeded in {elapsed:.1f}s.")
    if is_verbose() and result.stdout.strip():
        vlog("run: claude stdout follows --")
        print(result.stdout, file=sys.stderr)
    return 0


# ----------------------------------------------------------------------------------------
#   Main Entry Point
# ----------------------------------------------------------------------------------------


# ----------------------------------------------------------------------------------------
def main() -> int:
    """Entry point: parse arguments and dispatch to subcommand."""
    try:
        return _main_inner()
    except KeyboardInterrupt:
        return 0
    except SystemExit:
        raise
    except BaseException as e:
        t = "-------------------------------------------------------------------\n"
        t += "UNHANDLED EXCEPTION OCCURRED!!\n"
        t += "\n"
        t += traceback.format_exc()
        t += "\n"
        t += f"EXCEPTION: {type(e)} {e}\n"
        t += "-------------------------------------------------------------------\n"
        print(t, file=sys.stderr)
        return 1


# ----------------------------------------------------------------------------------------
def _main_inner() -> int:
    """Inner main function that does the actual work."""
    parser = _create_parser()
    args = parser.parse_args()

    set_verbose(bool(getattr(args, "verbose", False)))
    vlog(f"argv: {sys.argv}")
    vlog(f"parsed: {vars(args)}")

    # Handled here rather than by scanning sys.argv, so that a value which merely looks
    # like the flag cannot trigger it. Kept ahead of the platform check so it, like
    # --help and --version, still works when building on Linux.
    if args.license:
        print(_LICENCE_TEXT)
        return 0

    if args.command is None:
        parser.print_help()
        return 1

    if sys.platform != "darwin":
        print(
            f"goodmorning-claude requires macOS. Detected platform: {sys.platform}.",
            file=sys.stderr,
        )
        return 1

    commands: dict[str, _CommandHandler] = {
        "install": _cmd_install,
        "uninstall": _cmd_uninstall,
        "status": _cmd_status,
        "run": _cmd_run,
    }
    return commands[args.command](args)
