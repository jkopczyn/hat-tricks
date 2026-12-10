"""A fake Hat Tricks weekend for tests.

It is shaped like a weekend on purpose and must never be edited to resemble
the event's schedule, which exists only in the database.

Ported from port:src/lib/decoy.fixture.ts.
"""

import json
from datetime import datetime, timedelta

from hat_tricks.hats import HAT_IDS, HatId

# Friday 2020-01-03 00:00 at offset -08:00, as a wall clock.
_BASE_WALL = datetime(2020, 1, 3, 0, 0)


def _iso(minutes_from_base: int) -> str:
    wall = _BASE_WALL + timedelta(minutes=minutes_from_base)
    return f"{wall:%Y-%m-%dT%H:%M}:00-08:00"


def _h(hours: int) -> int:
    return hours * 60


# (from, to, length in minutes)
_BLOCKS: tuple[tuple[int, int, int], ...] = (
    (_h(14), _h(22), 240),  # Fri 14:00-22:00, 4 h
    (_h(22), _h(32), 600),  # Fri 22:00-Sat 08:00, overnight
    (_h(32), _h(46), 120),  # Sat 08:00-22:00, 2 h
    (_h(46), _h(57), 660),  # Sat 22:00-Sun 09:00, overnight
    (_h(57), _h(61), 20),  # Sun 09:00-13:00, 20 min
)


def _hats_for(index: int) -> list[HatId]:
    hats: list[HatId] = [HAT_IDS[index % len(HAT_IDS)]]
    if index % 3 == 2:
        hats.append(HAT_IDS[(index + 3) % len(HAT_IDS)])
    return hats


def _build_shifts() -> list[dict[str, object]]:
    shifts: list[dict[str, object]] = []
    for start, stop, length in _BLOCKS:
        at = start
        while at < stop:
            shifts.append(
                {
                    "start": _iso(at),
                    "end": _iso(at + length),
                    "hats": _hats_for(len(shifts)),
                }
            )
            at += length
    return shifts


DECOY_SHIFTS: list[dict[str, object]] = _build_shifts()

DECOY_JSON: str = json.dumps(DECOY_SHIFTS, separators=(",", ":"))
