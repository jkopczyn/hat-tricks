"""The shift schedule: parsing it, reading it, and editing it as a draft.

Track A owns the types and constants here. The function bodies are Track B's.
"""

from dataclasses import dataclass
from datetime import datetime
from typing import Literal

from hat_tricks.hats import HatId


class ScheduleParseError(ValueError):
    pass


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
    next_ends_at: datetime | None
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


def parse_schedule(raw: str | None) -> Schedule:
    raise NotImplementedError


def current_shift(schedule: Schedule, now: datetime) -> Shift | None:
    raise NotImplementedError


def next_shift(schedule: Schedule, now: datetime) -> Shift | None:
    raise NotImplementedError


def shift_state(schedule: Schedule, now: datetime) -> ShiftState:
    raise NotImplementedError


def stealable_hats(schedule: Schedule, at: datetime) -> tuple[HatId, ...]:
    raise NotImplementedError


def is_off_shift(schedule: Schedule, hat_id: HatId, at: datetime) -> bool:
    raise NotImplementedError


def draft_from_schedule(schedule: Schedule) -> ScheduleDraft:
    raise NotImplementedError


def draft_to_json(draft: ScheduleDraft) -> str:
    raise NotImplementedError


def add_shift(draft: ScheduleDraft) -> ScheduleDraft:
    raise NotImplementedError


def shift_changes_between(
    schedule: Schedule,
    from_: datetime,
    to: datetime,
    *,
    from_bound: Bound = "open",
    to_bound: Bound = "closed",
) -> list[datetime]:
    raise NotImplementedError
