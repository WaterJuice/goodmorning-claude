# ----------------------------------------------------------------------------------------
#   scheduler.py
#   ------------
#
#   launchd scheduler for macOS. Writes a LaunchAgent plist under ~/Library/LaunchAgents/
#   that fires `goodmorning-claude run` at a wall-clock time each day.
#
#   (c) 2026 WaterJuice — Released under the Unlicense; see LICENSE.
#
#   Version History
#   ---------------
#   Apr 2026 - Created
#   Jun 2026 - Support multiple daily fire times (StartCalendarInterval array)
#   Jul 2026 - Query launchd for the loaded state; refuse ephemeral installs;
#              roll the plist back when bootstrap fails
# ----------------------------------------------------------------------------------------

# ----------------------------------------------------------------------------------------
#   Imports
# ----------------------------------------------------------------------------------------

import os
import plistlib
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from typing import cast
from .log import vlog

# ----------------------------------------------------------------------------------------
#   Constants
# ----------------------------------------------------------------------------------------

LABEL = "com.waterjuice.goodmorning-claude"

# Env var used to pass the resolved absolute path of the `claude` binary from install
# time into scheduled `run` invocations, so the agent does not depend on PATH at fire
# time.
CLAUDE_BIN_ENV = "GOODMORNING_CLAUDE_BIN"

_PLIST_PATH = Path.home() / "Library" / "LaunchAgents" / f"{LABEL}.plist"
_LOG_DIR = Path.home() / "Library" / "Logs"
_LOG_PATH = _LOG_DIR / "goodmorning-claude.log"

# Roll the log over past this size. A ping writes two short lines, so this is generous
# enough that a rollover is a once-in-many-years event rather than routine housekeeping.
_LOG_MAX_BYTES = 1024 * 1024

# No launchctl call should be able to wedge a scheduled ping indefinitely.
_LAUNCHCTL_TIMEOUT = 10


# ----------------------------------------------------------------------------------------
#   Types
# ----------------------------------------------------------------------------------------


# ----------------------------------------------------------------------------------------
@dataclass(frozen=True)
class Status:
    """Snapshot of the installed schedule, and of whether it can actually run.

    Three separate things have to hold for the ping to fire, and each can fail on its
    own without disturbing the others — so each is reported separately rather than
    collapsed into one "installed" boolean:

    - `installed`: a readable plist is on disk.
    - `loaded`: launchd has the job registered. A plist booted out by hand, or left by a
      failed install, is installed but not loaded, and will never fire.
    - `program_exists` / `claude_bin_exists`: the absolute paths the plist records still
      exist. launchd registers a job by path and only discovers the path is dead when it
      tries to spawn it — so `loaded` stays True while the job fails at every fire.

    That last one is the subtle case. `launchctl print` reports a job whose program was
    deleted as perfectly healthy; only stat'ing the path finds it. Since this tool exists
    to be forgotten about, a schedule that cannot run must never be reported as one that
    can.
    """

    installed: bool
    loaded: bool
    times: tuple[tuple[int, int], ...]
    claude_bin: str | None
    # Absolute path to the goodmorning-claude executable recorded in ProgramArguments.
    program: str | None
    program_exists: bool
    claude_bin_exists: bool


# ----------------------------------------------------------------------------------------
#   Public API
# ----------------------------------------------------------------------------------------


# ----------------------------------------------------------------------------------------
def install(times: list[tuple[int, int]]) -> tuple[bool, str]:
    """Install the daily schedule at one or more fire times. Returns (ok, message).

    Duplicate times are collapsed and the set is sorted, so the plist always lists
    each (hour, minute) once in chronological order.
    """
    times = sorted(set(times))
    vlog(f"install: times={[f'{h:02d}:{m:02d}' for h, m in times]}")

    argv = _run_argv()
    vlog(f"install: ProgramArguments={argv}")

    # The plist bakes in an absolute path to this executable. If that path is somewhere
    # transient, launchd will keep firing it right up until the day it is deleted, and
    # then fail forever in a log nobody reads. Refuse before writing anything.
    ephemeral = _ephemeral_reason(Path(argv[0]))
    if ephemeral is not None:
        vlog(f"install: refusing ephemeral executable {argv[0]}")
        return False, (
            f"Refusing to install: goodmorning-claude is running from {ephemeral},"
            f" which can be deleted at any time.\n\n    {argv[0]}\n\n"
            "The schedule bakes in that path, so it would silently stop firing once the"
            " directory is cleaned up. Install it persistently first:\n\n"
            "    uv tool install goodmorning-claude\n"
            "    # or: pip install goodmorning-claude\n\n"
            "then re-run `goodmorning-claude install`."
        )

    vlog(f"install: ensuring directories {_PLIST_PATH.parent} and {_LOG_DIR}")
    _PLIST_PATH.parent.mkdir(parents=True, exist_ok=True)
    _LOG_DIR.mkdir(parents=True, exist_ok=True)

    env: dict[str, str] = {
        "PATH": os.environ.get("PATH", "/usr/local/bin:/usr/bin:/bin"),
    }
    # Deliberately NOT resolved: `claude` is typically a stable symlink into a versioned
    # directory (~/.local/bin/claude -> .../versions/2.1.110), and Claude Code retargets
    # it on every self-update. Resolving would pin the version and leave the schedule
    # pointing at a directory that the next update deletes. shutil.which already returns
    # an absolute path, which is all the plist needs.
    claude = shutil.which("claude")
    if claude is not None:
        env[CLAUDE_BIN_ENV] = claude
        vlog(f"install: pinned claude → {claude}")
    else:
        vlog("install: `claude` not on PATH; no pin")

    calendar = [{"Hour": hour, "Minute": minute} for hour, minute in times]
    plist: dict[str, object] = {
        "Label": LABEL,
        "ProgramArguments": argv,
        "StartCalendarInterval": calendar,
        "RunAtLoad": False,
        "EnvironmentVariables": env,
        "StandardOutPath": str(_LOG_PATH),
        "StandardErrorPath": str(_LOG_PATH),
    }

    vlog(f"install: writing plist to {_PLIST_PATH}")
    with _PLIST_PATH.open("wb") as f:
        plistlib.dump(plist, f)

    _bootout_quiet()
    ok, msg = _bootstrap()
    if not ok:
        # Roll back, so a plist on disk always means a schedule launchd has accepted.
        # Leaving it behind would make `status` report a healthy schedule that will
        # never fire.
        vlog("install: bootstrap failed; removing the plist we just wrote")
        _PLIST_PATH.unlink(missing_ok=True)
        return False, f"Failed to load the launchd agent (no changes kept): {msg}"

    if CLAUDE_BIN_ENV in env:
        claude_note = f" Resolved claude → {env[CLAUDE_BIN_ENV]}."
    else:
        claude_note = (
            " Warning: `claude` not on PATH at install time;"
            " schedule will rely on the LaunchAgent's PATH."
        )
    return True, f"Installed launchd agent at {_PLIST_PATH}.{claude_note}"


# ----------------------------------------------------------------------------------------
def uninstall() -> tuple[bool, str]:
    """Remove the daily schedule. Returns (ok, message)."""
    # Boot out unconditionally, even with no plist on disk: the agent can still be
    # loaded in launchd after the file was deleted by hand, and skipping the bootout
    # would leave it firing with no way for this tool to stop it.
    vlog("uninstall: booting out any loaded agent")
    _bootout_quiet()

    if not _PLIST_PATH.exists():
        vlog(f"uninstall: nothing at {_PLIST_PATH}")
        return True, "No launchd agent installed."
    vlog(f"uninstall: removing {_PLIST_PATH}")
    _PLIST_PATH.unlink(missing_ok=True)
    return True, f"Removed {_PLIST_PATH}"


# ----------------------------------------------------------------------------------------
def is_loaded() -> bool:
    """Return True if launchd currently has the agent registered."""
    return _launchctl("print", f"{_domain()}/{LABEL}").returncode == 0


# ----------------------------------------------------------------------------------------
def resolve_claude_bin() -> str | None:
    """Return the `claude` binary to ping, or None if it cannot be found.

    Prefers the absolute path pinned into the plist at install time, which is how a
    launchd-fired run finds `claude` without the shell init scripts that usually put it
    on PATH. Falls back to a PATH lookup for runs from an ordinary shell.
    """
    pinned = os.environ.get(CLAUDE_BIN_ENV)
    if pinned and Path(pinned).exists():
        vlog(f"run: using pinned claude from {CLAUDE_BIN_ENV}={pinned}")
        return pinned
    if pinned:
        # The pin outlived the binary (an uninstall, or a plist written by an older
        # version that pinned a versioned path). A PATH lookup is far more likely to
        # succeed than the dead path, so try it rather than failing outright.
        vlog(f"run: pinned claude {pinned} no longer exists; falling back to PATH")
    return shutil.which("claude")


# ----------------------------------------------------------------------------------------
def status() -> Status:
    """Return a full status snapshot from a single plist read plus a launchd query."""
    data = _load_plist()
    installed = data is not None
    program = _extract_program(data)
    claude_bin = _extract_claude_bin(data)
    return Status(
        installed=installed,
        # `and` short-circuits, so an uninstalled schedule costs no subprocess: it
        # cannot be loaded, and there is nothing to ask launchd about.
        loaded=installed and is_loaded(),
        times=_extract_times(data),
        claude_bin=claude_bin,
        program=program,
        # A path the plist records but which no longer exists means the job fails at
        # every fire, silently. Vacuously true when there is no path to check, so the
        # absence of a pin is not reported as a broken one.
        program_exists=program is None or Path(program).exists(),
        claude_bin_exists=claude_bin is None or Path(claude_bin).exists(),
    )


# ----------------------------------------------------------------------------------------
def trim_log() -> None:
    """Roll the launchd log over if it has grown past _LOG_MAX_BYTES.

    launchd appends to this file forever and nothing else rotates it. Called at the top
    of `run`, before anything is printed, so the current run's output lands in the fresh
    file. The previous contents are kept as a single `.1` sibling.

    Safe to do while launchd holds the file open: its handle is in append mode, so the
    next write lands at the (new) end of file rather than leaving a sparse hole.
    """
    try:
        if _LOG_PATH.stat().st_size <= _LOG_MAX_BYTES:
            return
    except OSError:
        return

    vlog(f"trim_log: {_LOG_PATH} exceeded {_LOG_MAX_BYTES} bytes; rolling over")
    try:
        _LOG_PATH.replace(_LOG_PATH.with_name(_LOG_PATH.name + ".1"))
    except OSError as e:
        # A log we cannot roll is not worth failing the ping over.
        vlog(f"trim_log: rollover failed ({e}); leaving the log as is")


# ----------------------------------------------------------------------------------------
#   Internals
# ----------------------------------------------------------------------------------------


# ----------------------------------------------------------------------------------------
def _load_plist() -> dict[str, Any] | None:
    """Read the installed plist, returning None if it is missing or malformed."""
    try:
        with _PLIST_PATH.open("rb") as f:
            return cast("dict[str, Any]", plistlib.load(f))
    except (OSError, plistlib.InvalidFileException):
        return None


# ----------------------------------------------------------------------------------------
def _extract_times(data: dict[str, Any] | None) -> tuple[tuple[int, int], ...]:
    """Extract the (hour, minute) fire times from a loaded plist dict.

    Handles both the array form (multiple times) and the legacy single-dict form
    written by older versions. Returns an empty tuple when nothing valid is found.
    """
    if data is None:
        return ()
    interval: Any = data.get("StartCalendarInterval")
    # launchd accepts either a single dict or an array of dicts; normalise to a list.
    entries: list[Any] = (
        cast("list[Any]", interval) if isinstance(interval, list) else [interval]
    )
    times: list[tuple[int, int]] = []
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        entry_d = cast("dict[str, Any]", entry)
        hour = entry_d.get("Hour")
        minute = entry_d.get("Minute")
        # Range-check: the plist is an editable file on disk, and launchd would reject
        # an out-of-range entry, so echoing one back from `status` would be a lie.
        if (
            isinstance(hour, int)
            and isinstance(minute, int)
            and 0 <= hour <= 23
            and 0 <= minute <= 59
        ):
            times.append((hour, minute))
    return tuple(times)


# ----------------------------------------------------------------------------------------
def _extract_program(data: dict[str, Any] | None) -> str | None:
    """Extract the executable launchd will run (ProgramArguments[0]), or None."""
    if data is None:
        return None
    argv = data.get("ProgramArguments")
    if not isinstance(argv, list):
        return None
    argv_l = cast("list[Any]", argv)
    if not argv_l:
        return None
    first = argv_l[0]
    return first if isinstance(first, str) else None


# ----------------------------------------------------------------------------------------
def _extract_claude_bin(data: dict[str, Any] | None) -> str | None:
    """Extract the pinned claude binary path from a loaded plist dict, or None."""
    if data is None:
        return None
    env = data.get("EnvironmentVariables")
    if not isinstance(env, dict):
        return None
    env_d = cast("dict[str, Any]", env)
    value = env_d.get(CLAUDE_BIN_ENV)
    return value if isinstance(value, str) else None


# ----------------------------------------------------------------------------------------
def _ephemeral_roots() -> list[tuple[Path, str]]:
    """Return (directory, description) pairs for locations whose contents are transient."""
    uv_cache = os.environ.get("UV_CACHE_DIR")
    uv_reason = "uv's cache (a `uvx` run)"
    roots: list[tuple[Path, str]] = []
    if uv_cache:
        roots.append((Path(uv_cache), uv_reason))
    roots.append((Path.home() / ".cache" / "uv", uv_reason))
    roots.append((Path.home() / "Library" / "Caches" / "uv", uv_reason))
    roots.append((Path(tempfile.gettempdir()), "a temporary directory"))
    return roots


# ----------------------------------------------------------------------------------------
def _ephemeral_reason(exe: Path) -> str | None:
    """Return a human description if `exe` lives somewhere transient, else None.

    A `uvx goodmorning-claude install` run resolves its own console script into the uv
    cache (e.g. ~/.cache/uv/archive-v0/<hash>/bin/), which `uv cache clean` and
    `uv cache prune` are free to delete. The same applies to anything run out of a temp
    directory. Baking such a path into a LaunchAgent produces a schedule that works
    perfectly until it silently does not.
    """
    resolved = exe.resolve()
    for root, reason in _ephemeral_roots():
        if resolved.is_relative_to(root.resolve()):
            return reason
    return None


# ----------------------------------------------------------------------------------------
def _run_argv() -> list[str]:
    """Return the argv that the LaunchAgent should invoke.

    Prefers the installed console script; falls back to `python -m` so dev
    environments without the script on the system PATH still work.
    """
    exe = shutil.which("goodmorning-claude")
    if exe and Path(exe).name == "goodmorning-claude":
        return [exe, "run"]
    return [sys.executable, "-m", "goodmorning_claude", "run"]


# ----------------------------------------------------------------------------------------
def _domain() -> str:
    """Return this user's launchd GUI domain target."""
    return f"gui/{os.getuid()}"


# ----------------------------------------------------------------------------------------
def _launchctl(*args: str, capture: bool = False) -> subprocess.CompletedProcess[str]:
    """Run /bin/launchctl and return the completed process.

    A launchd that never answers must not hang a scheduled ping, so every call is
    bounded by a timeout; a timeout or a missing binary is reported as a non-zero exit
    rather than raised, which is what every caller here wants. `capture` is opt-in
    because only bootstrap needs the output — `print` in particular dumps the job's
    whole property list, which we would only decode to throw away.
    """
    cmd = ["/bin/launchctl", *args]
    vlog(f"exec: {' '.join(cmd)}")
    try:
        sink = subprocess.PIPE if capture else subprocess.DEVNULL
        result = subprocess.run(  # noqa: S603
            cmd,
            stdout=sink,
            stderr=sink,
            text=True,
            timeout=_LAUNCHCTL_TIMEOUT,
        )
    except (OSError, subprocess.TimeoutExpired) as e:
        vlog(f"exec: launchctl {args[0]} failed: {e}")
        return subprocess.CompletedProcess(cmd, returncode=1, stdout="", stderr=str(e))
    vlog(f"exec: launchctl {args[0]} exited {result.returncode}")
    return result


# ----------------------------------------------------------------------------------------
def _bootstrap() -> tuple[bool, str]:
    """Load the plist into launchd. Returns (ok, error message)."""
    result = _launchctl("bootstrap", _domain(), str(_PLIST_PATH), capture=True)
    if result.returncode == 0:
        return True, ""
    return False, (result.stderr or "").strip() or (result.stdout or "").strip()


# ----------------------------------------------------------------------------------------
def _bootout_quiet() -> None:
    """Unload the agent, ignoring the common case where it was not loaded."""
    _launchctl("bootout", f"{_domain()}/{LABEL}")
