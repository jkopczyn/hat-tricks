"""What the public page is given. The browser never receives the schedule.

Track A owns the types and constants here. The function bodies are Track B's.
"""

import dataclasses
import json
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Literal

from hat_tricks.fmt import format_clock_time, format_shift_time
from hat_tricks.hats import BUILTIN_CATALOG, HatCatalog, HatId
from hat_tricks.schedule import (
    OnState,
    Schedule,
    ShiftState,
    StandingState,
    parse_schedule,
    shift_state,
)
from hat_tricks.score import (
    Bonus,
    LeaderRow,
    Steal,
    last_steals,
    rank_tallies,
    score_hats,
)
from hat_tricks.store.types import StealLogRow, public_name
from hat_tricks.timeutil import parse_iso_instant, to_iso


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
    # "The shift after that ends at Wed 12:00 PM", or, when the following
    # shift has no hats, "A shift break starts at Wed 12:00 PM and will end at Wed 1:00 PM".
    next_line: str | None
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
    bonuses: Sequence[Bonus] = (),
    catalog: HatCatalog = BUILTIN_CATALOG,
    on_schedule_error: Callable[[Exception], None] | None = None,
) -> HatTricksView:
    """Everything the public page needs, and nothing the schedule would reveal.

    Every field is built from the shift state rather than from the whole
    schedule, so a hat that is not on shift never reaches the browser.
    """
    schedule: Schedule = ()
    try:
        schedule = parse_schedule(raw_schedule, catalog)
    # A schedule that does not parse leaves the page on the standing tricorn.
    except Exception as error:
        if on_schedule_error is not None:
            on_schedule_error(error)

    state = shift_state(schedule, now)
    scores = score_hats(schedule, steals, now, hat_ids=catalog.ids, bonuses=bonuses)
    latest = last_steals(steals, now)

    def card(hat_id: HatId) -> HatCardView:
        hat = catalog.display(hat_id)
        steal = latest.get(hat_id)
        return HatCardView(
            id=hat_id,
            name=hat.name,
            art=hat.art,
            photo=hat.photo or hat.art,
            last_stolen=(
                LastStolen(
                    name=names.get(steal.user_id, "Unknown"),
                    at_label=format_shift_time(steal.stolen_at),
                )
                if steal is not None
                else None
            ),
        )

    if isinstance(state, OnState | StandingState):
        visible: tuple[HatId, ...] = state.hats
    elif state.kind == "done":
        visible = catalog.ids
    else:
        visible = ()

    return HatTricksView(
        now_iso=to_iso(now),
        now_label=format_clock_time(now),
        state=_build_state_view(state, card),
        overall=tuple(rank_tallies(scores.overall, names)),
        per_hat=tuple(
            PerHatBoard(
                id=hat_id,
                name=catalog.display(hat_id).name,
                rows=tuple(rank_tallies(scores.by_hat[hat_id], names)),
            )
            for hat_id in visible
        ),
    )


def _build_state_view(state: ShiftState, card: Callable[[HatId], HatCardView]) -> StateView:
    if state.kind == "on":
        return OnView(
            hats=tuple(card(hat_id) for hat_id in state.hats),
            ends_at=to_iso(state.ends_at),
            ends_at_label=format_shift_time(state.ends_at),
            next_line=_next_line_for(state),
        )
    if state.kind == "standing":
        return StandingView(hats=tuple(card(hat_id) for hat_id in state.hats))
    if state.kind == "off":
        return OffView(
            next_starts_at=to_iso(state.next_starts_at),
            next_starts_at_label=format_shift_time(state.next_starts_at),
        )
    return DoneView()


def _next_line_for(state: OnState) -> str | None:
    if state.next_ends_at is not None:
        return f"The shift after that ends at {format_shift_time(state.next_ends_at)}"
    if state.next_hats_start is not None:
        return (
            f"A shift break starts at {format_shift_time(state.ends_at)} "
            f"and will end at {format_shift_time(state.next_hats_start)}"
        )
    return None


def build_recent_steals(
    rows: Sequence[StealLogRow],
    now: datetime,
    limit: int = RECENT_STEALS_LIMIT,
    *,
    catalog: HatCatalog = BUILTIN_CATALOG,
) -> tuple[RecentStealView, ...]:
    """Rows newest first, as list_steal_log returns them.

    Rows with stolen_at after now are skipped. At most `limit` are returned.
    """
    recent: list[RecentStealView] = []
    for row in rows:
        if len(recent) == limit:
            break
        if row.stolen_at > now:
            continue
        hat = catalog.display(row.hat_id)
        has_photo = row.photo_id is not None
        recent.append(
            RecentStealView(
                id=row.id,
                thief=public_name(row.thief),
                hat_id=row.hat_id,
                hat_name=hat.name,
                at_label=format_shift_time(row.stolen_at),
                image=f"/photos/{row.photo_id}.jpg" if has_photo else hat.art,
                has_photo=has_photo,
            )
        )
    return tuple(recent)


def _first(value: str | Sequence[str] | None) -> str | None:
    if value is None or isinstance(value, str):
        return value
    return value[0] if len(value) > 0 else None


def _parse_steals_param(raw: str, catalog: HatCatalog) -> tuple[Steal, ...]:
    try:
        parsed = json.loads(raw)
    except ValueError:
        return ()
    if not isinstance(parsed, list):
        return ()

    steals: list[Steal] = []
    for entry in parsed:
        if not isinstance(entry, dict):
            continue
        stolen_at = parse_iso_instant(entry.get("stolenAt"))
        hat_id = entry.get("hatId")
        user_id = entry.get("userId")
        if not catalog.is_id(hat_id) or not isinstance(user_id, str) or stolen_at is None:
            continue
        steals.append(Steal(hat_id=hat_id, user_id=user_id, stolen_at=stolen_at))
    return tuple(steals)


def _parse_names_param(raw: str | None) -> dict[str, str]:
    if raw is None:
        return {}
    try:
        parsed = json.loads(raw)
    except ValueError:
        return {}
    if not isinstance(parsed, dict):
        return {}
    return {key: value for key, value in parsed.items() if isinstance(value, str)}


def preview_overrides(
    params: Mapping[str, str | Sequence[str]],
    app_env: str | None,
    *,
    catalog: HatCatalog = BUILTIN_CATALOG,
) -> PreviewOverrides | None:
    """Preview-only overrides. A str value is used as is; a sequence gives its first.

    A shifted clock counts only together with an override schedule, so the
    event schedule is never shown at a made-up time.
    """
    if app_env == "production":
        return None

    raw_schedule = _first(params.get("schedule"))
    if raw_schedule is None:
        return None

    now = parse_iso_instant(_first(params.get("now")))

    steals = _first(params.get("steals"))
    data = (
        PreviewData(
            steals=_parse_steals_param(steals, catalog),
            names=_parse_names_param(_first(params.get("names"))),
        )
        if steals is not None
        else None
    )

    return PreviewOverrides(raw_schedule=raw_schedule, now=now, data=data)


def view_to_json(value: object) -> str:
    """The view as JSON. Used by the tests that check what the browser is given."""
    return json.dumps(dataclasses.asdict(value), default=str)  # type: ignore[call-overload]
