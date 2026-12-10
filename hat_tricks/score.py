"""Scoring: theft points plus one point per shift change the thief held through.

Track A owns the types and constants here. The function bodies are Track B's.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta

from hat_tricks.hats import HatId
from hat_tricks.schedule import Schedule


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
class LeaderRow:
    rank: int
    user_id: str
    name: str
    steals: int
    points: int


THEFT_POINTS = 5
DEFAULT_GRACE = timedelta(seconds=60)


def score_hats(
    schedule: Schedule,
    steals: Sequence[Steal],
    now: datetime,
    *,
    grace: timedelta = DEFAULT_GRACE,
) -> HatScores:
    raise NotImplementedError


def rank_tallies(tallies: Sequence[Tally], names: Mapping[str, str]) -> list[LeaderRow]:
    raise NotImplementedError


def last_steals(steals: Sequence[Steal], now: datetime) -> dict[HatId, Steal]:
    raise NotImplementedError
