"""Scoring: theft points, points per shift change held through, and a bonus for
ending the hold that was in progress.

Track A owns the types and constants here. The function bodies are Track B's.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from hat_tricks.hats import HAT_IDS, HatId
from hat_tricks.schedule import Schedule, shift_changes_between


@dataclass(frozen=True)
class Steal:
    hat_id: HatId
    user_id: str  # person id
    stolen_at: datetime


@dataclass(frozen=True)
class Tally:
    user_id: str
    steals: int
    points: int


@dataclass(frozen=True)
class HatScores:
    overall: list[Tally]  # in first-seen order
    by_hat: dict[HatId, list[Tally]]  # one key per hat in HAT_IDS


@dataclass(frozen=True)
class Hold:
    """One player's longest continuous hold of one hat."""

    user_id: str
    length: timedelta


@dataclass(frozen=True)
class LeaderRow:
    rank: int
    user_id: str
    name: str
    steals: int
    points: int


@dataclass(frozen=True)
class MidSelfieScore:
    """A mid-selfie claim as scoring sees it: whose, which hat, and its status."""

    hat_id: HatId
    user_id: str
    stolen_at: datetime  # the steal the claim is on
    status: str


THEFT_POINTS = 5
MID_SELFIE_POINTS = 2
# A claim counts while the classifier has said yes (provisional) and once the
# victim or an admin has agreed (confirmed). Nothing else scores.
MID_SELFIE_SCORED: tuple[str, ...] = ("provisional", "confirmed")
DEFAULT_GRACE = timedelta(seconds=60)


_EARLIEST = datetime(1, 1, 1, tzinfo=UTC)


class _TallyBook:
    """Running steals and points per person, in first-seen order."""

    def __init__(self) -> None:
        self._rows: dict[str, tuple[int, int]] = {}

    def add(self, user_id: str, steals: int, points: int) -> None:
        held = self._rows.get(user_id, (0, 0))
        self._rows[user_id] = (held[0] + steals, held[1] + points)

    def list(self) -> list[Tally]:
        return [
            Tally(user_id=user_id, steals=steals, points=points)
            for user_id, (steals, points) in self._rows.items()
        ]


def _holding_points(changes: int) -> int:
    """Points for holding a hat through this many changes: 1 + 3 + 5 + ..."""
    return changes * changes


def streak_break_points(changes: int) -> int:
    """Points for ending a hold that lasted this many shift changes.

    The k-th shift change of the broken hold pays ceil(log2(k)): nothing for
    the first, 1 for the second, 2 each for the third and fourth, 3 each for
    the fifth through eighth, and so on. The totals are OEIS A001855: 0, 1, 3,
    5, 8, 11, 14, 17, 21, 25 for 1 to 10 changes. A hold of no shift changes
    pays nothing.
    """
    if changes <= 0:
        return 0
    # c = ceil(log2(changes)); the sum is changes * c - 2**c + 1.
    c = (changes - 1).bit_length()
    return changes * c - (1 << c) + 1


def _sorted_steals_up_to(steals: Sequence[Steal], hat_id: HatId, now: datetime) -> list[Steal]:
    matching = [s for s in steals if s.hat_id == hat_id and s.stolen_at <= now]
    return sorted(matching, key=lambda s: s.stolen_at)


def _effective_starts(
    hat_steals: Sequence[Steal], changes: Sequence[datetime], grace: timedelta
) -> list[datetime]:
    """The instant each steal is scored from.

    A steal within the grace window after a shift change is scored from the
    change, but only the first steal of that hat after it, so the effective
    starts stay in order.
    """
    starts: list[datetime] = []
    for index, steal in enumerate(hat_steals):
        stolen_at = steal.stolen_at
        earlier = [c for c in changes if c <= stolen_at]
        if not earlier or stolen_at - earlier[-1] > grace:
            starts.append(stolen_at)
            continue
        change = earlier[-1]
        previous = hat_steals[index - 1].stolen_at if index > 0 else None
        starts.append(stolen_at if previous is not None and previous > change else change)
    return starts


def score_hats(
    schedule: Schedule,
    steals: Sequence[Steal],
    now: datetime,
    *,
    grace: timedelta = DEFAULT_GRACE,
    claims: Sequence[MidSelfieScore] = (),
) -> HatScores:
    """Theft points, points per shift change held through, and a streak-break
    bonus for the hold each steal ended.

    A mid-selfie claim that counts adds MID_SELFIE_POINTS and no steal, to the
    overall board and to that hat's board.
    """
    changes = shift_changes_between(
        schedule, _EARLIEST, now, from_bound="closed", to_bound="closed"
    )

    overall = _TallyBook()
    by_hat: dict[HatId, list[Tally]] = {}

    for hat_id in HAT_IDS:
        hat_steals = _sorted_steals_up_to(steals, hat_id, now)
        starts = _effective_starts(hat_steals, changes, grace)
        book = _TallyBook()

        # The shift changes each steal held through, in order, so a steal can
        # pay its thief for the hold it broke. Every steal of a hat after the
        # first ends a hold, including a second steal reported by the player
        # who already had the hat.
        held_changes: list[int] = []
        for index, steal in enumerate(hat_steals):
            is_last = index == len(hat_steals) - 1
            held = len(
                shift_changes_between(
                    schedule,
                    starts[index],
                    now if is_last else starts[index + 1],
                    from_bound="closed",
                    to_bound="closed" if is_last else "open",
                )
            )
            points = THEFT_POINTS + _holding_points(held)
            if index > 0:
                points += streak_break_points(held_changes[index - 1])
            held_changes.append(held)
            book.add(steal.user_id, 1, points)
            overall.add(steal.user_id, 1, points)

        for claim in claims:
            if claim.hat_id != hat_id or claim.status not in MID_SELFIE_SCORED:
                continue
            if claim.stolen_at > now:
                continue
            book.add(claim.user_id, 0, MID_SELFIE_POINTS)
            overall.add(claim.user_id, 0, MID_SELFIE_POINTS)

        by_hat[hat_id] = book.list()

    return HatScores(overall=overall.list(), by_hat=by_hat)


def rank_tallies(tallies: Sequence[Tally], names: Mapping[str, str]) -> list[LeaderRow]:
    """A leaderboard: best first, with a shared rank for a tie."""
    rows = sorted(
        ((tally, names.get(tally.user_id, "Unknown")) for tally in tallies),
        key=lambda pair: (-pair[0].points, -pair[0].steals, pair[1].casefold(), pair[1]),
    )

    ranked: list[LeaderRow] = []
    for index, (tally, name) in enumerate(rows):
        previous = ranked[index - 1] if index > 0 else None
        tied = (
            previous is not None
            and previous.points == tally.points
            and previous.steals == tally.steals
        )
        ranked.append(
            LeaderRow(
                rank=previous.rank if tied and previous is not None else index + 1,
                user_id=tally.user_id,
                name=name,
                steals=tally.steals,
                points=tally.points,
            )
        )
    return ranked


def last_steals(steals: Sequence[Steal], now: datetime) -> dict[HatId, Steal]:
    """The most recent steal of each hat, ignoring the future."""
    latest: dict[HatId, Steal] = {}
    for steal in steals:
        if steal.stolen_at > now:
            continue
        held = latest.get(steal.hat_id)
        if held is None or steal.stolen_at >= held.stolen_at:
            latest[steal.hat_id] = steal
    return latest


def longest_holds(steals: Sequence[Steal], hat_id: HatId, now: datetime) -> list[Hold]:
    """Each player's longest continuous hold of this hat, longest first.

    A hold runs from a steal to the next steal of the same hat, or to now for
    the current holder, so the current holder's hold grows as the page
    refreshes. Holds are elapsed time; shift changes inside one do not split
    it. Players whose longest holds are equal keep the order of their steals.
    """
    hat_steals = _sorted_steals_up_to(steals, hat_id, now)

    longest: dict[str, timedelta] = {}
    for index, steal in enumerate(hat_steals):
        is_last = index == len(hat_steals) - 1
        ends_at = now if is_last else hat_steals[index + 1].stolen_at
        length = ends_at - steal.stolen_at
        held = longest.get(steal.user_id)
        if held is None or length > held:
            longest[steal.user_id] = length

    holds = [Hold(user_id=user_id, length=length) for user_id, length in longest.items()]
    holds.sort(key=lambda hold: hold.length, reverse=True)
    return holds
