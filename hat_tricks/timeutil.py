"""Event-local time helpers. Everything the game shows is in Pacific time."""

from datetime import UTC, datetime
from zoneinfo import ZoneInfo

PACIFIC = ZoneInfo("America/Los_Angeles")

_WALL_LENGTH = len("YYYY-MM-DDTHH:MM")


def utc_now() -> datetime:
    return datetime.now(UTC)


def _require_aware(at: datetime) -> datetime:
    if at.tzinfo is None or at.tzinfo.utcoffset(at) is None:
        raise ValueError(f"expected a timezone-aware datetime: {at!r}")
    return at


def to_iso(at: datetime) -> str:
    """UTC with milliseconds, the way JavaScript's toISOString writes it."""
    utc = _require_aware(at).astimezone(UTC)
    return f"{utc:%Y-%m-%dT%H:%M:%S}.{utc.microsecond // 1000:03d}Z"


def parse_iso_instant(value: object) -> datetime | None:
    """The instant an ISO string names, in UTC, or None when it does not parse.

    A string without an offset is taken as UTC. Non-strings give None.
    """
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value.strip())
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


def to_pacific_wall(at: datetime) -> str:
    """The datetime-local value ("2026-11-06T14:00") for an instant, in Pacific."""
    return f"{_require_aware(at).astimezone(PACIFIC):%Y-%m-%dT%H:%M}"


def from_pacific_wall(wall: str) -> datetime | None:
    """The instant a Pacific wall-clock time names, or None if malformed.

    Ambiguous wall times (the hour that repeats when daylight saving ends) and
    skipped ones (the hour that does not exist when it starts) use fold=0, so
    an ambiguous time means the first of the two and a skipped time means the
    instant the offset before the switch would put it at.
    """
    text = wall.strip()
    if len(text) != _WALL_LENGTH:
        return None
    try:
        naive = datetime.strptime(text, "%Y-%m-%dT%H:%M")
    except ValueError:
        return None
    return naive.replace(tzinfo=PACIFIC, fold=0).astimezone(UTC)
