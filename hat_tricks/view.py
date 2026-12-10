"""What the public page is given. The browser never receives the schedule.

Track A owns the types and constants here. The function bodies are Track B's.
"""

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Literal

from hat_tricks.hats import HatId
from hat_tricks.score import LeaderRow, Steal
from hat_tricks.store.types import StealLogRow


@dataclass(frozen=True)
class LastStolen:
    name: str
    at_label: str


@dataclass(frozen=True)
class HatCardView:
    id: HatId
    name: str
    art: str
    photo: str  # hat.photo, or hat.art when the hat has no photo
    last_stolen: LastStolen | None


@dataclass(frozen=True)
class OnView:
    hats: tuple[HatCardView, ...]
    ends_at: str  # to_iso
    ends_at_label: str
    next_line: str | None  # "The shift after that ends at Wed 12:00 PM"
    kind: Literal["on"] = "on"


@dataclass(frozen=True)
class OffView:
    next_starts_at: str
    next_starts_at_label: str
    kind: Literal["off"] = "off"


@dataclass(frozen=True)
class DoneView:
    kind: Literal["done"] = "done"


@dataclass(frozen=True)
class StandingView:
    hats: tuple[HatCardView, ...]
    kind: Literal["standing"] = "standing"


StateView = OnView | OffView | DoneView | StandingView


@dataclass(frozen=True)
class PerHatBoard:
    id: HatId
    name: str
    rows: tuple[LeaderRow, ...]


@dataclass(frozen=True)
class HatTricksView:
    now_iso: str
    now_label: str
    state: StateView
    overall: tuple[LeaderRow, ...]
    per_hat: tuple[PerHatBoard, ...]


@dataclass(frozen=True)
class RecentStealView:
    id: str
    thief: str  # public_name of the thief
    hat_id: HatId
    hat_name: str
    at_label: str  # format_shift_time(stolen_at)
    image: str  # "/photos/<photo_id>.jpg", or the hat's art when there is no photo
    has_photo: bool


@dataclass(frozen=True)
class PreviewData:
    steals: tuple[Steal, ...]
    names: dict[str, str]


@dataclass(frozen=True)
class PreviewOverrides:
    raw_schedule: str
    now: datetime | None = None
    data: PreviewData | None = None


RECENT_STEALS_LIMIT = 12


def build_hat_tricks_view(
    *,
    raw_schedule: str | None,
    steals: Sequence[Steal],
    names: Mapping[str, str],
    now: datetime,
    on_schedule_error: Callable[[Exception], None] | None = None,
) -> HatTricksView:
    raise NotImplementedError


def build_recent_steals(
    rows: Sequence[StealLogRow], now: datetime, limit: int = RECENT_STEALS_LIMIT
) -> tuple[RecentStealView, ...]:
    """Rows newest first, as list_steal_log returns them.

    Rows with stolen_at after now are skipped. At most `limit` are returned.
    """
    raise NotImplementedError


def preview_overrides(
    params: Mapping[str, str | Sequence[str]], app_env: str | None
) -> PreviewOverrides | None:
    """A str value is used as is; a sequence gives its first element."""
    raise NotImplementedError


def view_to_json(value: object) -> str:
    """json.dumps(dataclasses.asdict(value), default=str); used by secrecy tests."""
    raise NotImplementedError
