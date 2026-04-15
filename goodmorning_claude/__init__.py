# ----------------------------------------------------------------------------------------
#   goodmorning-claude
#   ------------------
#
#   Schedule a morning ping to the Claude CLI to trigger the 5-hour usage window.
#
#   (c) 2026 WaterJuice — Released under the Unlicense; see LICENSE.
#
#   Version History
#   ---------------
#   Apr 2026 - Created
# ----------------------------------------------------------------------------------------

# ----------------------------------------------------------------------------------------
#   Version
# ----------------------------------------------------------------------------------------

from .version import VERSION_STR

__version__ = VERSION_STR
__all__ = ["__version__"]
