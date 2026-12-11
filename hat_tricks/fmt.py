"""Time labels for the page, in Pacific time.

The labels are built by hand rather than through a locale formatter, so the
output does not depend on the system locale or on the installed ICU version.
"""

from datetime import datetime, timedelta

from hat_tricks.timeutil import PACIFIC, parse_iso_instant

_WEEKDAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")


def _instant(at: datetime | str) -> datetime:
    """The Pacific wall clock for an instant. A str is parsed as ISO."""
    if isinstance(at, str):
        parsed = parse_iso_instant(at)
        if parsed is None:
            raise ValueError(f"not an ISO timestamp: {at!r}")
        return parsed.astimezone(PACIFIC)
    if at.tzinfo is None or at.tzinfo.utcoffset(at) is None:
        raise ValueError(f"expected a timezone-aware datetime: {at!r}")
    return at.astimezone(PACIFIC)


def _label(at: datetime | str, *, seconds: bool) -> str:
    wall = _instant(at)
    hour = wall.hour % 12 or 12
    meridiem = "AM" if wall.hour < 12 else "PM"
    clock = f"{hour}:{wall.minute:02d}"
    if seconds:
        clock += f":{wall.second:02d}"
    return f"{_WEEKDAYS[wall.weekday()]} {clock} {meridiem}"


def format_shift_time(at: datetime | str) -> str:
    """A shift label in Pacific time, like Sat 3:45 PM."""
    return _label(at, seconds=False)


def format_clock_time(at: datetime | str) -> str:
    """A clock label in Pacific time, with seconds, like Sat 3:45:07 PM."""
    return _label(at, seconds=True)


def format_hold_length(length: timedelta) -> str:
    """How long a hold lasted, like 2h 05m, or 45m under an hour.

    Seconds are dropped rather than rounded. A length of zero or less reads 0m.
    """
    minutes = max(int(length.total_seconds()) // 60, 0)
    hours, remainder = divmod(minutes, 60)
    if hours == 0:
        return f"{remainder}m"
    return f"{hours}h {remainder:02d}m"
