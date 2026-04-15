# ----------------------------------------------------------------------------------------
#   test_parse_time.py
#   ------------------
#
#   Tests for the HH:MM parser used by the install subcommand.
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

import argparse
import pytest
from goodmorning_claude.cli import _parse_time

# ----------------------------------------------------------------------------------------
#   Tests
# ----------------------------------------------------------------------------------------


# ----------------------------------------------------------------------------------------
@pytest.mark.parametrize(
    "value,expected",
    [
        ("07:05", (7, 5)),
        ("00:00", (0, 0)),
        ("23:59", (23, 59)),
        ("7:5", (7, 5)),
    ],
)
def test_parse_time_valid(value: str, expected: tuple[int, int]) -> None:
    assert _parse_time(value) == expected


# ----------------------------------------------------------------------------------------
@pytest.mark.parametrize(
    "value",
    ["", "07", "24:00", "07:60", "-1:00", "07:-1", "abc:05", "07:xx", "07:05:00"],
)
def test_parse_time_invalid(value: str) -> None:
    with pytest.raises(argparse.ArgumentTypeError):
        _parse_time(value)
