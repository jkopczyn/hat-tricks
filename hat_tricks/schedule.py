"""The shift schedule: parsing it, reading it, and editing it as a draft.

Track A owns the types and constants here. The function bodies are Track B's.
"""

import json
import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from random import Random
from typing import Literal

from hat_tricks.hats import HAT_IDS, HatId, is_hat_id
from hat_tricks.timeutil import from_pacific_wall, to_iso, to_pacific_wall


class ScheduleParseError(ValueError):
    pass


class ShiftPlanError(ValueError):
    """A request generate_shifts cannot meet."""


# The editor renders one card per shift and posts them all back, so a very
# long window is refused rather than turned into a page nobody can use.
MAX_GENERATED_SHIFTS = 200

# How many random orderings to try before accepting a pattern that repeats a
# hat on consecutive shifts. Only reached when the counts leave no choice.
_PATTERN_ATTEMPTS = 40


@dataclass(frozen=True)
class Shift:
    start: datetime
    end: datetime
    hats: tuple[HatId, ...]  # 0 to 6 ids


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


def _parse_hats(value: object, prefix: str) -> tuple[HatId, ...]:
    """The hat ids of one shift. Zero to six, with no duplicates."""
    if not isinstance(value, list):
        raise ScheduleParseError(f"{prefix}hats must be an array")
    hats: list[HatId] = []
    for entry in value:
        if not is_hat_id(entry):
            named = json.dumps(entry, separators=(",", ":"), ensure_ascii=False)
            raise ScheduleParseError(f"{prefix}unknown hat id: {named}")
        if entry in hats:
            raise ScheduleParseError(f"{prefix}duplicate hat id: {entry}")
        hats.append(entry)
    return tuple(hats)


def parse_schedule(raw: str | None) -> Schedule:
    """The schedule a JSON value names. None, blank and "[]" are all empty.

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
        hats = _parse_hats(entry.get("hats"), prefix)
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


def draft_to_json(draft: ScheduleDraft) -> str:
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
    parse_schedule(json_text)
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


def _shift_bounds(
    start: datetime, end: datetime, length: timedelta
) -> list[tuple[datetime, datetime]]:
    """The shift boundaries covering [start, end), the last one possibly shorter."""
    bounds: list[tuple[datetime, datetime]] = []
    at = start
    while at < end:
        bounds.append((at, min(at + length, end)))
        at += length
    return bounds


def _hat_counts(
    hats: tuple[HatId, ...], shifts: int, per_shift: int, rng: Random
) -> dict[HatId, int]:
    """How many shifts each hat is on. The counts differ by at most one.

    Which hats get the extra shift is random, so the pattern is not biased
    toward the hats that come first in the list.
    """
    base, extra = divmod(shifts * per_shift, len(hats))
    order = list(hats)
    rng.shuffle(order)
    return {hat: base + (1 if index < extra else 0) for index, hat in enumerate(order)}


def _one_pattern(
    hats: tuple[HatId, ...],
    counts: dict[HatId, int],
    shifts: int,
    per_shift: int,
    rng: Random,
    *,
    allow_repeats: bool,
) -> list[tuple[HatId, ...]] | None:
    """One attempt at a pattern with these counts, or None when it ran out.

    A hat with as many shifts left as there are shifts left has to be on this
    one, so it is taken first; the rest of the shift is filled from the hats
    with the most shifts left that were not on the shift before, ties broken at
    random. Without allow_repeats the attempt gives up rather than put a hat on
    two shifts in a row.
    """
    remaining = dict(counts)
    previous: tuple[HatId, ...] = ()
    pattern: list[tuple[HatId, ...]] = []
    for index in range(shifts):
        left = shifts - index
        order = list(hats)
        rng.shuffle(order)
        order.sort(key=lambda hat: -remaining[hat])

        picked = [hat for hat in order if remaining[hat] == left]
        if not allow_repeats and any(hat in previous for hat in picked):
            return None
        if len(picked) > per_shift:  # pragma: no cover - the counts always add up
            return None
        for hat in order:
            if len(picked) == per_shift:
                break
            if remaining[hat] > 0 and hat not in picked and hat not in previous:
                picked.append(hat)
        if len(picked) < per_shift:
            if not allow_repeats:
                return None
            for hat in order:
                if len(picked) == per_shift:
                    break
                if remaining[hat] > 0 and hat not in picked:
                    picked.append(hat)
        if len(picked) < per_shift:  # pragma: no cover - the counts always add up
            return None

        for hat in picked:
            remaining[hat] -= 1
        previous = tuple(picked)
        pattern.append(previous)
    return pattern


def _balanced_assignment(
    hats: tuple[HatId, ...], shifts: int, per_shift: int, seed: int
) -> list[tuple[HatId, ...]]:
    """The hats of each shift that has hats, in order.

    Repeats on consecutive shifts are only accepted after every attempt at a
    pattern without them has failed, which happens when twice the hats per
    shift is more than the number of hats.
    """
    for attempt in range(_PATTERN_ATTEMPTS):
        rng = Random(f"{seed}-{attempt}")
        counts = _hat_counts(hats, shifts, per_shift, rng)
        pattern = _one_pattern(hats, counts, shifts, per_shift, rng, allow_repeats=False)
        if pattern is not None:
            return pattern
    rng = Random(f"{seed}-repeats")
    counts = _hat_counts(hats, shifts, per_shift, rng)
    pattern = _one_pattern(hats, counts, shifts, per_shift, rng, allow_repeats=True)
    if pattern is None:  # pragma: no cover - the counts always add up
        raise ShiftPlanError("no shift pattern fits those numbers")
    return pattern


def generate_shifts(
    *,
    start: datetime,
    end: datetime,
    shift_minutes: int,
    hats_per_shift: int,
    null_shifts: int,
    seed: int,
    hats: Sequence[HatId] = HAT_IDS,
) -> Schedule:
    """A random but balanced shift pattern for one window, from a seed.

    The window is split into shifts of `shift_minutes`, the last one shorter
    when the window does not divide evenly. Every hat appears a number of times
    within one of every other hat, and no hat is on two shifts in a row unless
    `hats_per_shift` is large enough that some hat has to be. `null_shifts`
    shifts get no hats at all, at random positions other than the first.

    The same seed always gives the same pattern. Impossible requests raise
    ShiftPlanError.
    """
    if not hats:
        raise ShiftPlanError("there are no hats to put on shift")
    if not 0 <= hats_per_shift <= len(hats):
        raise ShiftPlanError(f"hats per shift must be between 0 and {len(hats)}")
    if shift_minutes < 1:
        raise ShiftPlanError("the shift length must be at least one minute")
    if end <= start:
        raise ShiftPlanError("the last shift has to end after the first one starts")
    window = end - start
    # The shift length is compared in minutes before it becomes a timedelta,
    # because a number too large for a timedelta is a refusal, not a crash.
    if shift_minutes > window // timedelta(minutes=1):
        raise ShiftPlanError("the window is shorter than one shift")
    length = timedelta(minutes=shift_minutes)

    # The count comes from arithmetic rather than from the list of boundaries,
    # so a window of a thousand years is refused without being walked.
    whole, remainder = divmod(window, length)
    total = whole + (1 if remainder else 0)
    if total > MAX_GENERATED_SHIFTS:
        raise ShiftPlanError(
            f"that window is {total} shifts long; "
            f"the most that can be generated at once is {MAX_GENERATED_SHIFTS}"
        )
    bounds = _shift_bounds(start, end, length)
    if null_shifts < 0:
        raise ShiftPlanError("the number of null shifts cannot be negative")
    if null_shifts > total - 1:
        raise ShiftPlanError(
            f"{total} shifts have room for at most {total - 1} null shifts, "
            "because the first shift is never null"
        )

    filled = total - null_shifts
    assignment = _balanced_assignment(tuple(hats), filled, hats_per_shift, seed)
    null_at = set(
        Random(f"{seed}-nulls").sample(range(1, total), null_shifts) if null_shifts else ()
    )

    rows = iter(assignment)
    return tuple(
        Shift(
            start=shift_start,
            end=shift_end,
            hats=() if index in null_at else next(rows),
        )
        for index, (shift_start, shift_end) in enumerate(bounds)
    )
