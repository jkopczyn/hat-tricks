"""What the public page is given. The browser never receives the schedule.

Track A owns the types and constants here. The function bodies are Track B's.
"""

import dataclasses
import json
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Literal

from hat_tricks.fmt import format_clock_time, format_hold_length, format_shift_time
from hat_tricks.hats import HAT_IDS, HatId, hat_by_id, is_hat_id
from hat_tricks.schedule import (
    OnState,
    Schedule,
    ShiftState,
    StandingState,
    parse_schedule,
    shift_state,
)
from hat_tricks.score import (
    LeaderRow,
    MidSelfieScore,
    Steal,
    last_steals,
    longest_holds,
    rank_tallies,
    score_hats,
)
from hat_tricks.store.types import MidSelfieClaim, StealLogRow, public_name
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
class HoldRow:
    user_id: str
    name: str
    length_label: str  # format_hold_length of the hold


@dataclass(frozen=True)
class PerHatBoard:
    id: HatId
    name: str
    rows: tuple[LeaderRow, ...]
    holds: tuple[HoldRow, ...] = ()


@dataclass(frozen=True)
class RecordBoard:
    """One hat that is not on shift, with the top row of its leaderboard."""

    id: HatId
    name: str
    rows: tuple[LeaderRow, ...]  # the tied first-rank rows, or empty for no steals


@dataclass(frozen=True)
class HatTricksView:
    now_iso: str
    now_label: str
    state: StateView
    overall: tuple[LeaderRow, ...]
    per_hat: tuple[PerHatBoard, ...]
    records: tuple[RecordBoard, ...] = ()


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
class MidSelfieBanner:
    """The yes-or-no question one victim is asked about one claim against them."""

    claim_id: str
    thief: str
    hat_name: str
    question: str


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
LONGEST_HOLDS_LIMIT = 3

# The statuses whose claims the victim is still asked about.
MID_SELFIE_UNANSWERED: tuple[str, ...] = ("pending", "provisional")


def mid_selfie_scores(
    claims: Sequence[MidSelfieClaim], rows: Sequence[StealLogRow]
) -> tuple[MidSelfieScore, ...]:
    """Claims as scoring takes them, by looking each steal up in the log.

    A claim whose steal is not in the log is left out, so a claim can never
    score for a steal that is gone.
    """
    by_id = {row.id: row for row in rows}
    scores: list[MidSelfieScore] = []
    for claim in claims:
        row = by_id.get(claim.steal_id)
        if row is None:
            continue
        scores.append(
            MidSelfieScore(
                hat_id=row.hat_id,
                user_id=row.person_id,
                stolen_at=row.stolen_at,
                status=claim.status,
            )
        )
    return tuple(scores)


def mid_selfie_question(thief: str, hat_name: str) -> str:
    return f"Did {thief} take the {hat_name} while you were taking your selfie?"


def build_mid_selfie_banners(
    claims: Sequence[MidSelfieClaim],
    rows: Sequence[StealLogRow],
    viewer_person_id: str | None,
) -> tuple[MidSelfieBanner, ...]:
    """The unanswered claims against this visitor, in the order they came in.

    Nothing is returned for a visitor the app cannot name, so the public page
    shows a banner only to the victim's own phone.
    """
    if viewer_person_id is None:
        return ()
    by_id = {row.id: row for row in rows}
    banners: list[MidSelfieBanner] = []
    for claim in claims:
        if claim.victim_person_id != viewer_person_id:
            continue
        if claim.status not in MID_SELFIE_UNANSWERED:
            continue
        row = by_id.get(claim.steal_id)
        if row is None:
            continue
        thief = public_name(row.thief)
        hat_name = hat_by_id(row.hat_id).name
        banners.append(
            MidSelfieBanner(
                claim_id=claim.id,
                thief=thief,
                hat_name=hat_name,
                question=mid_selfie_question(thief, hat_name),
            )
        )
    return tuple(banners)


def build_hat_tricks_view(
    *,
    raw_schedule: str | None,
    steals: Sequence[Steal],
    names: Mapping[str, str],
    now: datetime,
    claims: Sequence[MidSelfieScore] = (),
    on_schedule_error: Callable[[Exception], None] | None = None,
) -> HatTricksView:
    """Everything the public page needs, and nothing the schedule would reveal.

    Every field is built from the shift state rather than from the whole
    schedule, so a hat that is not on shift never reaches the browser.
    """
    schedule: Schedule = ()
    try:
        schedule = parse_schedule(raw_schedule)
    # A schedule that does not parse leaves the page on the standing tricorn.
    except Exception as error:
        if on_schedule_error is not None:
            on_schedule_error(error)

    state = shift_state(schedule, now)
    scores = score_hats(schedule, steals, now, claims=claims)
    latest = last_steals(steals, now)

    def card(hat_id: HatId) -> HatCardView:
        hat = hat_by_id(hat_id)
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

    # Once the last shift is over nothing can be stolen again, so a hold stops
    # at the end of the weekend rather than growing for as long as the page is
    # up. Without a schedule there is no end, and the hold runs to the clock.
    holds_until = min(now, schedule[-1].end) if schedule else now

    def board(hat_id: HatId) -> PerHatBoard:
        return PerHatBoard(
            id=hat_id,
            name=hat_by_id(hat_id).name,
            rows=tuple(rank_tallies(scores.by_hat[hat_id], names)),
            holds=tuple(
                HoldRow(
                    user_id=hold.user_id,
                    name=names.get(hold.user_id, "Unknown"),
                    length_label=format_hold_length(hold.length),
                )
                for hold in longest_holds(steals, hat_id, holds_until)[:LONGEST_HOLDS_LIMIT]
            ),
        )

    def record(hat_id: HatId) -> RecordBoard:
        rows = rank_tallies(scores.by_hat[hat_id], names)
        return RecordBoard(
            id=hat_id,
            name=hat_by_id(hat_id).name,
            rows=tuple(row for row in rows if row.rank == 1),
        )

    # Record holders name the hats that are not on shift. The off state names
    # no hat at all, and the done state already has every hat's leaderboard.
    if isinstance(state, OnState | StandingState):
        visible: tuple[HatId, ...] = state.hats
        records = tuple(record(hat_id) for hat_id in HAT_IDS if hat_id not in visible)
    elif state.kind == "done":
        visible = HAT_IDS
        records = ()
    else:
        visible = ()
        records = ()

    return HatTricksView(
        now_iso=to_iso(now),
        now_label=format_clock_time(now),
        state=_build_state_view(state, card),
        overall=tuple(rank_tallies(scores.overall, names)),
        per_hat=tuple(board(hat_id) for hat_id in visible),
        records=records,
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
    rows: Sequence[StealLogRow], now: datetime, limit: int = RECENT_STEALS_LIMIT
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
        hat = hat_by_id(row.hat_id)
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


def _parse_steals_param(raw: str) -> tuple[Steal, ...]:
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
        if not is_hat_id(hat_id) or not isinstance(user_id, str) or stolen_at is None:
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
    params: Mapping[str, str | Sequence[str]], app_env: str | None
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
            steals=_parse_steals_param(steals),
            names=_parse_names_param(_first(params.get("names"))),
        )
        if steals is not None
        else None
    )

    return PreviewOverrides(raw_schedule=raw_schedule, now=now, data=data)


def view_to_json(value: object) -> str:
    """The view as JSON. Used by the tests that check what the browser is given."""
    return json.dumps(dataclasses.asdict(value), default=str)  # type: ignore[call-overload]
