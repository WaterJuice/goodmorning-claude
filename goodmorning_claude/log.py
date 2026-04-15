# ----------------------------------------------------------------------------------------
#   log.py
#   ------
#
#   Tiny verbose-logging facility. The CLI calls set_verbose() once after parsing
#   arguments; scheduler.py and cli.py then sprinkle vlog() calls at points worth
#   surfacing under -v / --verbose. Output goes to stderr, prefixed for grep-ability.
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

import sys

# ----------------------------------------------------------------------------------------
#   State
# ----------------------------------------------------------------------------------------

_verbose: bool = False

# ----------------------------------------------------------------------------------------
#   Public API
# ----------------------------------------------------------------------------------------


# ----------------------------------------------------------------------------------------
def set_verbose(enabled: bool) -> None:
    """Enable or disable verbose logging."""
    global _verbose
    _verbose = enabled


# ----------------------------------------------------------------------------------------
def is_verbose() -> bool:
    """Return True if verbose logging is currently enabled."""
    return _verbose


# ----------------------------------------------------------------------------------------
def vlog(msg: str) -> None:
    """Print msg to stderr if verbose logging is enabled."""
    if _verbose:
        print(f"[goodmorning-claude] {msg}", file=sys.stderr)
