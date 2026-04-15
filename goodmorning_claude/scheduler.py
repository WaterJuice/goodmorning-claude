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
    time: tuple[int, int] | None
    claude_bin: str | None


# ----------------------------------------------------------------------------------------
#   Public API
# ----------------------------------------------------------------------------------------


# ----------------------------------------------------------------------------------------
def install(hour: int, minute: int) -> tuple[bool, str]:
    """Install the daily schedule. Returns (ok, message)."""
    vlog(f"install: hour={hour:02d} minute={minute:02d}")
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

    plist: dict[str, object] = {
        "Label": LABEL,
        "ProgramArguments": argv,
        "StartCalendarInterval": {"Hour": hour, "Minute": minute},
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
def scheduled_time() -> tuple[int, int] | None:
    """Return (hour, minute) of the installed schedule, or None if not installed."""
    return _extract_time(_load_plist())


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
        time=_extract_time(data),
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
def _extract_time(data: dict[str, Any] | None) -> tuple[int, int] | None:
    """Extract (hour, minute) from a loaded plist dict, or None if absent."""
    if data is None:
        return None
    interval = data.get("StartCalendarInterval")
    if not isinstance(interval, dict):
        return None
    interval_d = cast("dict[str, Any]", interval)
    hour = interval_d.get("Hour")
    minute = interval_d.get("Minute")
    if isinstance(hour, int) and isinstance(minute, int):
        return (hour, minute)
    return None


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
