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
# ----------------------------------------------------------------------------------------

# ----------------------------------------------------------------------------------------
#   Imports
# ----------------------------------------------------------------------------------------

import pytest
from goodmorning_claude import log as glog

# ----------------------------------------------------------------------------------------
#   Fixtures
# ----------------------------------------------------------------------------------------


# ----------------------------------------------------------------------------------------
@pytest.fixture(autouse=True)
def _reset_verbose() -> None:
    """Reset the module-level verbose flag before every test."""
    glog.set_verbose(False)
