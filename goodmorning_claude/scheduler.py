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
# ----------------------------------------------------------------------------------------

# ----------------------------------------------------------------------------------------
#   Imports
# ----------------------------------------------------------------------------------------

import os
import plistlib
import shutil
import subprocess
import sys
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


# ----------------------------------------------------------------------------------------
#   Types
# ----------------------------------------------------------------------------------------


# ----------------------------------------------------------------------------------------
@dataclass(frozen=True)
class Status:
    """Snapshot of the installed schedule, built from a single plist read."""

    installed: bool
    times: tuple[tuple[int, int], ...]
    claude_bin: str | None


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
    vlog(f"install: ensuring directories {_PLIST_PATH.parent} and {_LOG_DIR}")
    _PLIST_PATH.parent.mkdir(parents=True, exist_ok=True)
    _LOG_DIR.mkdir(parents=True, exist_ok=True)

    env: dict[str, str] = {
        "PATH": os.environ.get("PATH", "/usr/local/bin:/usr/bin:/bin"),
    }
    claude = shutil.which("claude")
    if claude is not None:
        env[CLAUDE_BIN_ENV] = str(Path(claude).resolve())
        vlog(f"install: pinned claude → {env[CLAUDE_BIN_ENV]}")
    else:
        vlog("install: `claude` not on PATH; no pin")

    argv = _run_argv()
    vlog(f"install: ProgramArguments={argv}")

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
        return False, f"Wrote {_PLIST_PATH} but failed to load: {msg}"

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
    if not _PLIST_PATH.exists():
        vlog(f"uninstall: nothing at {_PLIST_PATH}")
        return True, "No launchd agent installed."
    vlog(f"uninstall: removing {_PLIST_PATH}")
    _bootout_quiet()
    _PLIST_PATH.unlink(missing_ok=True)
    return True, f"Removed {_PLIST_PATH}"


# ----------------------------------------------------------------------------------------
def is_installed() -> bool:
    """Return True if a readable plist is currently installed."""
    return _load_plist() is not None


# ----------------------------------------------------------------------------------------
def scheduled_times() -> tuple[tuple[int, int], ...]:
    """Return the (hour, minute) fire times of the installed schedule, or () if none."""
    return _extract_times(_load_plist())


# ----------------------------------------------------------------------------------------
def installed_claude_bin() -> str | None:
    """Return the absolute claude path embedded in the installed plist, or None."""
    return _extract_claude_bin(_load_plist())


# ----------------------------------------------------------------------------------------
def status() -> Status:
    """Return a full status snapshot from a single plist read."""
    data = _load_plist()
    return Status(
        installed=data is not None,
        times=_extract_times(data),
        claude_bin=_extract_claude_bin(data),
    )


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
        if isinstance(hour, int) and isinstance(minute, int):
            times.append((hour, minute))
    return tuple(times)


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
def _bootstrap() -> tuple[bool, str]:
    uid = os.getuid()
    cmd = ["/bin/launchctl", "bootstrap", f"gui/{uid}", str(_PLIST_PATH)]
    vlog(f"exec: {' '.join(cmd)}")
    result = subprocess.run(cmd, capture_output=True, text=True)  # noqa: S603
    vlog(f"exec: launchctl bootstrap exited {result.returncode}")
    if result.returncode == 0:
        return True, ""
    return False, result.stderr.strip() or result.stdout.strip()


# ----------------------------------------------------------------------------------------
def _bootout_quiet() -> None:
    uid = os.getuid()
    cmd = ["/bin/launchctl", "bootout", f"gui/{uid}/{LABEL}"]
    vlog(f"exec: {' '.join(cmd)}")
    result = subprocess.run(cmd, capture_output=True, text=True)  # noqa: S603
    vlog(f"exec: launchctl bootout exited {result.returncode}")
