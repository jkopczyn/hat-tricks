"""Time labels for the page, in Pacific time.

Track B writes the bodies. A str input is parsed with parse_iso_instant, and
an unparseable str raises ValueError.
"""

from datetime import datetime


def format_shift_time(at: datetime | str) -> str:
    """A shift label in Pacific time, like Sat 3:45 PM."""
    raise NotImplementedError


def format_clock_time(at: datetime | str) -> str:
    """A clock label in Pacific time, with seconds, like Sat 3:45:07 PM."""
    raise NotImplementedError
