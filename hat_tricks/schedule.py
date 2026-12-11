"""The shift schedule: parsing it, reading it, and editing it as a draft.

Track A owns the types and constants here. The function bodies are Track B's.
"""

import json
import re
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Literal

from hat_tricks.hats import BUILTIN_CATALOG, HatCatalog, HatId
from hat_tricks.timeutil import from_pacific_wall, to_iso, to_pacific_wall


class ScheduleParseError(ValueError):
    pass


@dataclass(frozen=True)
class Shift:
    start: datetime
    end: datetime
    hats: tuple[HatId, ...]  # the ids of the hats on shift, in any number


Schedule = tuple[Shift, ...]


@dataclass(frozen=True)
class OnState:
    hats: tuple[HatId, ...]  # never empty
    ends_at: datetime
    # The end of the following shift, when that shift has hats.
    next_ends_at: datetime | None
    # When the following shift has no hats: the start of the next shift that
    # has hats, or None when there is none.
    next_hats_start: datetime | None = None
    kind: Literal["on"] = "on"


@dataclass(frozen=True)
class OffState:
    next_starts_at: datetime
    kind: Literal["off"] = "off"


@dataclass(frozen=True)
class DoneState:
    kind: Literal["done"] = "done"


@dataclass(frozen=True)
class StandingState:
    hats: tuple[HatId, ...]
    kind: Literal["standing"] = "standing"


ShiftState = OnState | OffState | DoneState | StandingState

STANDING_HATS: tuple[HatId, ...] = ("tricorn",)

Bound = Literal["open", "closed"]


@dataclass(frozen=True)
class DraftRow:
    start: str  # Pacific wall time "YYYY-MM-DDTHH:MM", or "" if not filled in
    hats: tuple[str, ...]  # as submitted; draft_to_json rejects unknown ids


@dataclass(frozen=True)
class ScheduleDraft:
    rows: tuple[DraftRow, ...]
    end: str  # Pacific wall time of the last shift's end, or ""


_TIMESTAMP = re.compile(
    r"^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})"
    r"(?::(\d{2})(?:\.(\d{1,3}))?)?(Z|([+-])(\d{2}):(\d{2}))$"
)


def _parse_instant(value: object, field: str, prefix: str) -> datetime:
    """One ISO timestamp from the schedule JSON, as a UTC instant."""
    if not isinstance(value, str):
        raise ScheduleParseError(f"{prefix}{field} must be a string")
    match = _TIMESTAMP.fullmatch(value)
    if match is None:
        raise ScheduleParseError(
            f"{prefix}{field} must be an ISO timestamp with an offset: {value}"
        )
    year, month, day, hour, minute, second, fraction, zone, sign, off_h, off_m = match.groups()
    milliseconds = int(fraction.ljust(3, "0")) if fraction else 0
    try:
        wall = datetime(
            int(year),
            int(month),
            int(day),
            int(hour),
            int(minute),
            int(second) if second else 0,
            milliseconds * 1000,
            tzinfo=UTC,
        )
    except ValueError as error:
        raise ScheduleParseError(
            f"{prefix}{field} is not a valid date and time: {value}"
        ) from error

    offset = timedelta(0)
    if zone != "Z":
        if int(off_h) > 14 or int(off_m) > 59:
            raise ScheduleParseError(f"{prefix}{field} has an out-of-range offset: {value}")
        offset = timedelta(hours=int(off_h), minutes=int(off_m))
        if sign == "-":
            offset = -offset
    return wall - offset


def _parse_hats(value: object, prefix: str, catalog: HatCatalog) -> tuple[HatId, ...]:
    """The hat ids of one shift: any of the catalog's, with no duplicates."""
    if not isinstance(value, list):
        raise ScheduleParseError(f"{prefix}hats must be an array")
    hats: list[HatId] = []
    for entry in value:
        if not catalog.is_id(entry):
            named = json.dumps(entry, separators=(",", ":"), ensure_ascii=False)
            raise ScheduleParseError(f"{prefix}unknown hat id: {named}")
        if entry in hats:
            raise ScheduleParseError(f"{prefix}duplicate hat id: {entry}")
        hats.append(entry)
    return tuple(hats)


def parse_schedule(raw: str | None, catalog: HatCatalog = BUILTIN_CATALOG) -> Schedule:
    """The schedule a JSON value names. None, blank and "[]" are all empty.

    A hat id the catalog does not have is invalid, so a schedule is parsed
    with the catalog that was in play when it was saved or later.

    Anything invalid raises ScheduleParseError.
    """
    if raw is None or raw.strip() == "":
        return ()

    try:
        parsed = json.loads(raw)
    except ValueError as error:
        raise ScheduleParseError(f"not valid JSON: {error}") from error
    if not isinstance(parsed, list):
        raise ScheduleParseError("must be a JSON array of shifts")

    shifts: list[Shift] = []
    for index, entry in enumerate(parsed):
        prefix = f"shift {index + 1}: "
        if not isinstance(entry, dict):
            raise ScheduleParseError(f"{prefix}must be an object")
        start = _parse_instant(entry.get("start"), "start", prefix)
        end = _parse_instant(entry.get("end"), "end", prefix)
        if end <= start:
            raise ScheduleParseError(f"{prefix}end must be after start")
        hats = _parse_hats(entry.get("hats"), prefix, catalog)
        if shifts and shifts[-1].end != start:
            raise ScheduleParseError(
                f"{prefix}must start when the previous shift ends (shifts are contiguous)"
            )
        shifts.append(Shift(start=start, end=end, hats=hats))
    return tuple(shifts)


def current_shift(schedule: Schedule, now: datetime) -> Shift | None:
    """The shift with start <= now < end, or None."""
    for shift in schedule:
        if shift.start <= now < shift.end:
            return shift
    return None


def next_shift(schedule: Schedule, now: datetime) -> Shift | None:
    """The first shift with start >= now, whatever its hats, or None."""
    for shift in schedule:
        if shift.start >= now:
            return shift
    return None


def shift_state(schedule: Schedule, now: datetime) -> ShiftState:
    """What the page says about the game right now.

    A shift with no hats is nothing to steal, so it reads as off (or done when
    no later shift has hats) rather than as an on state with no hat cards.
    """
    if not schedule:
        return StandingState(hats=STANDING_HATS)

    for index, shift in enumerate(schedule):
        if shift.start <= now < shift.end and shift.hats:
            following = schedule[index + 1] if index + 1 < len(schedule) else None
            if following is None or following.hats:
                return OnState(
                    hats=shift.hats,
                    ends_at=shift.end,
                    next_ends_at=following.end if following else None,
                )
            later = next((later for later in schedule[index + 1 :] if later.hats), None)
            return OnState(
                hats=shift.hats,
                ends_at=shift.end,
                next_ends_at=None,
                next_hats_start=later.start if later else None,
            )

    for shift in schedule:
        if shift.start >= now and shift.hats:
            return OffState(next_starts_at=shift.start)
    return DoneState()


def stealable_hats(schedule: Schedule, at: datetime) -> tuple[HatId, ...]:
    """The hats that could be stolen at this instant."""
    if not schedule:
        return STANDING_HATS
    shift = current_shift(schedule, at)
    return shift.hats if shift else ()


def is_off_shift(schedule: Schedule, hat_id: HatId, at: datetime) -> bool:
    """Whether stealing this hat at this instant breaks the shift rule."""
    return hat_id not in stealable_hats(schedule, at)


def draft_from_schedule(schedule: Schedule) -> ScheduleDraft:
    """The editor's view of a schedule: each shift's Pacific start, and one end."""
    return ScheduleDraft(
        rows=tuple(
            DraftRow(start=to_pacific_wall(shift.start), hats=shift.hats) for shift in schedule
        ),
        end=to_pacific_wall(schedule[-1].end) if schedule else "",
    )


def draft_to_json(draft: ScheduleDraft, catalog: HatCatalog = BUILTIN_CATALOG) -> str:
    """The JSON to store for a draft. Rows may be in any order.

    Every shift ends when the next one starts, so the editor cannot produce a
    gap. parse_schedule's errors apply to the result.
    """
    if not draft.rows:
        return "[]"

    def instant(wall: str, label: str) -> str:
        at = from_pacific_wall(wall)
        if at is None:
            raise ScheduleParseError(f"{label} needs a date and time")
        return to_iso(at)

    rows = sorted(
        (
            (instant(row.start, f"shift {index + 1}"), row.hats)
            for index, row in enumerate(draft.rows)
        ),
        key=lambda row: row[0],
    )
    if len({start for start, _ in rows}) < len(rows):
        raise ScheduleParseError("two shifts start at the same time")
    end = instant(draft.end, "the last shift's end")

    shifts = [
        {
            "start": start,
            "end": rows[index + 1][0] if index + 1 < len(rows) else end,
            "hats": list(hats),
        }
        for index, (start, hats) in enumerate(rows)
    ]
    json_text = json.dumps(shifts, separators=(",", ":"))
    parse_schedule(json_text, catalog)
    return json_text


def add_shift(draft: ScheduleDraft) -> ScheduleDraft:
    """Append a shift starting at the draft's end, as long as the last one."""
    rows = (*draft.rows, DraftRow(start=draft.end, hats=()))
    last = draft.rows[-1] if draft.rows else None
    end = from_pacific_wall(draft.end)
    last_start = from_pacific_wall(last.start) if last is not None else None
    if end is None or last_start is None:
        return ScheduleDraft(rows=rows, end=draft.end)
    length = max(end - last_start, timedelta(0))
    return ScheduleDraft(rows=rows, end=to_pacific_wall(end + length))


def shift_changes_between(
    schedule: Schedule,
    from_: datetime,
    to: datetime,
    *,
    from_bound: Bound = "open",
    to_bound: Bound = "closed",
) -> list[datetime]:
    """Distinct boundary instants of the shifts that have hats, ascending.

    The default bounds are (from, to]. Zero-hat shifts contribute nothing, so a
    zero-hat shift between two shifts with hats scores like a gap. An instant
    where a shift with hats meets a zero-hat shift still counts, because it is
    a boundary of the shift with hats.
    """
    if from_ > to:
        return []

    instants: set[datetime] = set()
    for shift in schedule:
        if shift.hats:
            instants.add(shift.start)
            instants.add(shift.end)

    def within(instant: datetime) -> bool:
        after_start = instant >= from_ if from_bound == "closed" else instant > from_
        before_end = instant <= to if to_bound == "closed" else instant < to
        return after_start and before_end

    return sorted(instant for instant in instants if within(instant))
