"""Ported from port:src/lib/score.test.ts, plus cases for zero-hat shifts."""

import json
from collections.abc import Sequence
from datetime import datetime, timedelta

import pytest

from hat_tricks.hats import HAT_IDS, HatId
from hat_tricks.schedule import Schedule, parse_schedule
from hat_tricks.score import (
    MID_SELFIE_POINTS,
    Hold,
    MidSelfieScore,
    Steal,
    Tally,
    last_steals,
    longest_holds,
    rank_tallies,
    score_hats,
    streak_break_points,
)
from tests.logic.decoy_fixture import DECOY_JSON


def at(hhmmss: str) -> datetime:
    return datetime.fromisoformat(f"2020-01-01T{hhmmss}-08:00")


def pacific(iso: str) -> datetime:
    return datetime.fromisoformat(f"{iso}-08:00")


SCHEDULE: Schedule = parse_schedule(
    json.dumps(
        [
            {
                "start": "2020-01-01T10:00:00-08:00",
                "end": "2020-01-01T11:00:00-08:00",
                "hats": ["wizard"],
            },
            {
                "start": "2020-01-01T11:00:00-08:00",
                "end": "2020-01-01T12:00:00-08:00",
                "hats": ["crown"],
            },
            {
                "start": "2020-01-01T12:00:00-08:00",
                "end": "2020-01-01T13:00:00-08:00",
                "hats": ["fuzzy"],
            },
        ]
    )
)

# 10-11 wizard, two zero-hat shifts, 13-14 crown, then a trailing zero-hat shift.
ZERO_HAT_SCHEDULE: Schedule = parse_schedule(
    json.dumps(
        [
            {
                "start": "2020-01-01T10:00:00-08:00",
                "end": "2020-01-01T11:00:00-08:00",
                "hats": ["wizard"],
            },
            {
                "start": "2020-01-01T11:00:00-08:00",
                "end": "2020-01-01T12:00:00-08:00",
                "hats": [],
            },
            {
                "start": "2020-01-01T12:00:00-08:00",
                "end": "2020-01-01T13:00:00-08:00",
                "hats": [],
            },
            {
                "start": "2020-01-01T13:00:00-08:00",
                "end": "2020-01-01T14:00:00-08:00",
                "hats": ["crown"],
            },
            {
                "start": "2020-01-01T14:00:00-08:00",
                "end": "2020-01-01T15:00:00-08:00",
                "hats": [],
            },
        ]
    )
)

NO_GRACE = timedelta(0)


def steal(hat_id: HatId, user_id: str, stolen_at: datetime) -> Steal:
    return Steal(hat_id=hat_id, user_id=user_id, stolen_at=stolen_at)


def points(tallies: Sequence[Tally], user_id: str) -> int:
    return next((t.points for t in tallies if t.user_id == user_id), 0)


def steal_count(tallies: Sequence[Tally], user_id: str) -> int:
    return next((t.steals for t in tallies if t.user_id == user_id), 0)


class TestScoreHats:
    def test_returns_empty_tallies_when_there_are_no_steals(self) -> None:
        scores = score_hats(SCHEDULE, [], at("12:30:00"), grace=NO_GRACE)
        assert scores.overall == []
        assert set(scores.by_hat) == set(HAT_IDS)
        for rows in scores.by_hat.values():
            assert rows == []

    def test_gives_theft_points_for_a_steal_with_no_changes_after_it(self) -> None:
        scores = score_hats(
            SCHEDULE,
            [steal("wizard", "a", at("10:30:00"))],
            at("10:45:00"),
            grace=NO_GRACE,
        )
        assert scores.overall == [Tally(user_id="a", steals=1, points=5)]

    def test_gives_1_3_5_for_three_changes_held_through(self) -> None:
        scores = score_hats(
            SCHEDULE,
            [steal("wizard", "a", at("09:30:00"))],
            at("12:30:00"),
            grace=NO_GRACE,
        )
        assert points(scores.overall, "a") == 14

    def test_restarts_the_streak_when_the_hat_changes_hands_and_comes_back(self) -> None:
        scores = score_hats(
            SCHEDULE,
            [
                steal("wizard", "a", at("09:30:00")),
                steal("wizard", "b", at("10:30:00")),
                steal("wizard", "a", at("11:30:00")),
            ],
            at("12:30:00"),
            grace=NO_GRACE,
        )
        # Each of the last two steals breaks a hold of one shift change, for
        # which the issue #3 bonus is 0. The schedule has too few changes to
        # show the restart alongside a nonzero bonus.
        assert points(scores.overall, "a") == 12
        assert steal_count(scores.overall, "a") == 2
        assert points(scores.overall, "b") == 6

    def test_gives_a_change_at_the_instant_of_a_steal_to_the_new_thief(self) -> None:
        scores = score_hats(
            SCHEDULE,
            [
                steal("wizard", "a", at("09:30:00")),
                steal("wizard", "b", at("12:00:00")),
            ],
            at("12:30:00"),
            grace=NO_GRACE,
        )
        # Ada holds through 10:00 and 11:00. Bo gets the 12:00 change and
        # broke a hold of two shift changes: 6 plus the issue #3 bonus of 1.
        assert points(scores.overall, "a") == 9
        assert points(scores.overall, "b") == 7

    def test_counts_a_change_at_exactly_now_for_the_current_holder(self) -> None:
        scores = score_hats(
            SCHEDULE,
            [steal("wizard", "a", at("10:30:00"))],
            at("11:00:00"),
            grace=NO_GRACE,
        )
        assert points(scores.overall, "a") == 6

    def test_never_counts_one_change_for_two_holders(self) -> None:
        scores = score_hats(
            SCHEDULE,
            [
                steal("wizard", "a", at("10:30:00")),
                steal("wizard", "b", at("11:00:00")),
            ],
            at("11:00:00"),
            grace=NO_GRACE,
        )
        assert points(scores.overall, "a") == 5
        assert points(scores.overall, "b") == 6

    def test_keeps_two_hats_separate_per_hat_and_summed_overall(self) -> None:
        scores = score_hats(
            SCHEDULE,
            [
                steal("wizard", "a", at("09:30:00")),
                steal("crown", "a", at("09:30:00")),
            ],
            at("11:30:00"),
            grace=NO_GRACE,
        )
        assert scores.by_hat["wizard"] == [Tally(user_id="a", steals=1, points=9)]
        assert scores.by_hat["crown"] == [Tally(user_id="a", steals=1, points=9)]
        assert scores.overall == [Tally(user_id="a", steals=2, points=18)]

    def test_ignores_steals_after_now(self) -> None:
        scores = score_hats(
            SCHEDULE,
            [steal("wizard", "a", at("12:30:00"))],
            at("11:30:00"),
            grace=NO_GRACE,
        )
        assert scores.overall == []

    def test_scores_a_steal_inside_the_grace_window_from_the_shift_change(self) -> None:
        steals = [
            steal("wizard", "a", at("09:30:00")),
            steal("wizard", "b", at("12:00:30")),
        ]
        # Bo's totals include the issue #3 bonus for the hold Bo broke: two
        # shift changes (bonus 1) when the grace window moves the steal back,
        # three (bonus 3) when it does not.
        graced = score_hats(SCHEDULE, steals, at("12:30:00"))
        assert points(graced.overall, "a") == 9
        assert points(graced.overall, "b") == 7

        late = score_hats(
            SCHEDULE,
            [steals[0], steal("wizard", "b", at("12:01:30"))],
            at("12:30:00"),
        )
        assert points(late.overall, "a") == 14
        assert points(late.overall, "b") == 8

        off = score_hats(SCHEDULE, steals, at("12:30:00"), grace=NO_GRACE)
        assert points(off.overall, "a") == 14
        assert points(off.overall, "b") == 8

    def test_moves_only_the_first_steal_of_a_hat_back_to_a_change(self) -> None:
        scores = score_hats(
            SCHEDULE,
            [
                steal("wizard", "a", at("09:30:00")),
                steal("wizard", "b", at("12:00:20")),
                steal("wizard", "c", at("12:00:40")),
            ],
            at("12:30:00"),
        )
        assert points(scores.overall, "a") == 9
        # Bo broke a hold of two shift changes, so issue #3 adds 1. Cy broke
        # Bo's hold of one shift change, for which the bonus is 0.
        assert points(scores.overall, "b") == 7
        assert points(scores.overall, "c") == 5

    def test_scores_a_zero_hat_shift_like_a_gap_between_shifts(self) -> None:
        # The 11:00 and 13:00 boundaries of the wizard and crown shifts count;
        # the 12:00 boundary between the two zero-hat shifts does not.
        scores = score_hats(
            ZERO_HAT_SCHEDULE,
            [steal("wizard", "a", at("10:30:00"))],
            at("13:30:00"),
        )
        assert points(scores.overall, "a") == 9

    def test_adds_nothing_for_trailing_zero_hat_shifts(self) -> None:
        scores = score_hats(
            ZERO_HAT_SCHEDULE,
            [steal("crown", "b", at("13:30:00"))],
            at("15:30:00"),
        )
        assert points(scores.overall, "b") == 6

    def test_scores_a_steal_made_during_a_zero_hat_shift(self) -> None:
        # Scoring does not check whether the hat was on shift; the admin
        # reverses an off-shift steal by deleting it.
        scores = score_hats(
            ZERO_HAT_SCHEDULE,
            [steal("wizard", "a", at("11:30:00"))],
            at("11:45:00"),
        )
        assert points(scores.overall, "a") == 5


class TestStreakBreakPoints:
    """OEIS A001855: the sum of ceil(log2(k)) for k = 1 to n."""

    @pytest.mark.parametrize(
        ("changes", "expected"),
        [
            (0, 0),
            (1, 0),
            (2, 1),
            (3, 3),
            (4, 5),
            (5, 8),
            (8, 17),
            (9, 21),
            (16, 49),
            (17, 54),
        ],
    )
    def test_pays_the_a001855_total_for_a_hold(self, changes: int, expected: int) -> None:
        assert streak_break_points(changes) == expected


class TestStreakBreakBonus:
    """Issue #3: breaking a hold of n shift changes pays A001855(n)."""

    def test_pays_the_thief_for_the_hold_it_broke(self) -> None:
        # Ada holds through 10:00, 11:00 and 12:00, so Bo's steal breaks a hold
        # of three shift changes and earns 3 on top of its own 5.
        scores = score_hats(
            SCHEDULE,
            [
                steal("wizard", "a", at("09:30:00")),
                steal("wizard", "b", at("12:30:00")),
            ],
            at("12:45:00"),
            grace=NO_GRACE,
        )
        assert points(scores.overall, "a") == 14
        assert points(scores.overall, "b") == 8

    def test_adds_no_steals_and_shows_on_that_hats_board(self) -> None:
        scores = score_hats(
            SCHEDULE,
            [
                steal("wizard", "a", at("09:30:00")),
                steal("wizard", "b", at("12:30:00")),
            ],
            at("12:45:00"),
            grace=NO_GRACE,
        )
        assert steal_count(scores.overall, "b") == 1
        assert scores.by_hat["wizard"] == [
            Tally(user_id="a", steals=1, points=14),
            Tally(user_id="b", steals=1, points=8),
        ]

    def test_pays_nothing_for_breaking_a_hold_of_no_shift_changes(self) -> None:
        scores = score_hats(
            SCHEDULE,
            [
                steal("wizard", "a", at("10:10:00")),
                steal("wizard", "b", at("10:30:00")),
            ],
            at("10:45:00"),
            grace=NO_GRACE,
        )
        assert points(scores.overall, "a") == 5
        assert points(scores.overall, "b") == 5

    def test_pays_each_of_two_breaks_in_a_row(self) -> None:
        # Ada holds through 10:00 and 11:00, Bo through 12:00 and the 13:00 end
        # of the last shift, so each hold is two changes and Bo and Cy each
        # earn 1 for breaking it.
        scores = score_hats(
            SCHEDULE,
            [
                steal("wizard", "a", at("09:30:00")),
                steal("wizard", "b", at("11:30:00")),
                steal("wizard", "c", at("13:30:00")),
            ],
            at("13:45:00"),
            grace=NO_GRACE,
        )
        assert points(scores.overall, "a") == 9
        assert points(scores.overall, "b") == 10
        assert points(scores.overall, "c") == 6

    def test_pays_nothing_to_the_first_steal_of_a_hat(self) -> None:
        scores = score_hats(
            SCHEDULE,
            [steal("wizard", "a", at("10:30:00"))],
            at("10:45:00"),
            grace=NO_GRACE,
        )
        assert points(scores.overall, "a") == 5

    def test_counts_the_broken_hold_with_the_zero_hat_rule(self) -> None:
        # The 12:00 boundary between the two zero-hat shifts is not a change, so
        # Ada's hold is two changes (11:00 and 13:00) and Bo earns 1.
        scores = score_hats(
            ZERO_HAT_SCHEDULE,
            [
                steal("wizard", "a", at("10:30:00")),
                steal("wizard", "b", at("13:30:00")),
            ],
            at("13:45:00"),
            grace=NO_GRACE,
        )
        assert points(scores.overall, "a") == 9
        assert points(scores.overall, "b") == 6

    def test_pays_a_player_who_reports_the_same_hat_twice_in_a_row(self) -> None:
        # score_hats already treats two steals in a row by one player as two
        # separate holds, each with its own theft points and holding points, so
        # the second one is paid for the hold the first one ended. Ada gets 5
        # plus 4 for holding through 10:00 and 11:00, then 5 plus 1 for
        # breaking that hold, plus 1 for holding through 12:00.
        scores = score_hats(
            SCHEDULE,
            [
                steal("wizard", "a", at("09:30:00")),
                steal("wizard", "a", at("11:30:00")),
            ],
            at("12:30:00"),
            grace=NO_GRACE,
        )
        assert points(scores.overall, "a") == 16
        assert steal_count(scores.overall, "a") == 2


class TestRankTallies:
    names = {"a": "Ada", "b": "Bo", "c": "Cy"}

    def test_orders_by_points_then_steals_then_name(self) -> None:
        rows = rank_tallies(
            [
                Tally(user_id="a", steals=1, points=5),
                Tally(user_id="b", steals=2, points=10),
                Tally(user_id="c", steals=3, points=5),
            ],
            self.names,
        )
        assert [row.user_id for row in rows] == ["b", "c", "a"]
        assert [row.rank for row in rows] == [1, 2, 3]

    def test_shares_a_rank_on_equal_points_and_steals_then_skips_to_the_position(self) -> None:
        rows = rank_tallies(
            [
                Tally(user_id="a", steals=1, points=5),
                Tally(user_id="b", steals=1, points=5),
                Tally(user_id="c", steals=1, points=1),
            ],
            self.names,
        )
        assert [row.rank for row in rows] == [1, 1, 3]
        assert [row.name for row in rows] == ["Ada", "Bo", "Cy"]

    def test_falls_back_to_unknown_for_a_missing_name(self) -> None:
        rows = rank_tallies([Tally(user_id="zz", steals=1, points=5)], {})
        assert rows[0].name == "Unknown"


class TestLastSteals:
    def test_takes_the_latest_steal_per_hat_ignoring_the_future(self) -> None:
        result = last_steals(
            [
                steal("wizard", "a", at("10:00:00")),
                steal("wizard", "b", at("10:30:00")),
                steal("crown", "c", at("12:30:00")),
            ],
            at("11:30:00"),
        )
        assert result["wizard"].user_id == "b"
        assert "crown" not in result
        assert "fuzzy" not in result

    def test_breaks_ties_by_input_order_and_keeps_the_recorded_time(self) -> None:
        result = last_steals(
            [
                steal("wizard", "a", at("11:00:30")),
                steal("wizard", "b", at("11:00:30")),
            ],
            at("11:30:00"),
        )
        assert result["wizard"].user_id == "b"
        assert result["wizard"].stolen_at == at("11:00:30")


class TestTheDecoyWeekend:
    schedule: Schedule = parse_schedule(DECOY_JSON)

    def test_scores_a_friday_steal_through_four_changes(self) -> None:
        scores = score_hats(
            self.schedule,
            [steal("wizard", "a", pacific("2020-01-03T15:00:00"))],
            pacific("2020-01-04T11:00:00"),
        )
        assert points(scores.overall, "a") == 21

    def test_scores_a_sunday_steal_through_the_20_minute_shifts(self) -> None:
        scores = score_hats(
            self.schedule,
            [steal("crown", "b", pacific("2020-01-05T09:05:00"))],
            pacific("2020-01-05T10:00:00"),
        )
        assert points(scores.overall, "b") == 14

    def test_sums_both_thieves_in_the_overall_table(self) -> None:
        scores = score_hats(
            self.schedule,
            [
                steal("wizard", "a", pacific("2020-01-03T15:00:00")),
                steal("crown", "b", pacific("2020-01-05T09:05:00")),
            ],
            pacific("2020-01-05T10:00:00"),
        )
        assert sorted(tally.user_id for tally in scores.overall) == ["a", "b"]


class TestLongestHolds:
    def test_returns_nothing_for_a_hat_nobody_has_stolen(self) -> None:
        assert longest_holds([steal("wizard", "a", at("10:30:00"))], "crown", at("11:00:00")) == []

    def test_runs_a_single_hold_to_now(self) -> None:
        holds = longest_holds([steal("wizard", "a", at("10:30:00"))], "wizard", at("11:00:00"))
        assert holds == [Hold(user_id="a", length=timedelta(minutes=30))]

    def test_ends_a_hold_at_the_next_steal_of_that_hat(self) -> None:
        holds = longest_holds(
            [
                steal("wizard", "a", at("10:00:00")),
                steal("wizard", "b", at("10:20:00")),
            ],
            "wizard",
            at("11:00:00"),
        )
        assert holds == [
            Hold(user_id="b", length=timedelta(minutes=40)),
            Hold(user_id="a", length=timedelta(minutes=20)),
        ]

    def test_takes_the_longest_of_two_holds_by_the_same_player(self) -> None:
        holds = longest_holds(
            [
                steal("wizard", "a", at("10:00:00")),
                steal("wizard", "b", at("10:10:00")),
                steal("wizard", "a", at("10:20:00")),
                steal("wizard", "b", at("10:50:00")),
            ],
            "wizard",
            at("11:00:00"),
        )
        # Ada held 10 minutes, then 30; Bo held 10 minutes, then 10 to now.
        assert holds == [
            Hold(user_id="a", length=timedelta(minutes=30)),
            Hold(user_id="b", length=timedelta(minutes=10)),
        ]

    def test_orders_the_holds_longest_first(self) -> None:
        holds = longest_holds(
            [
                steal("crown", "a", at("10:00:00")),
                steal("crown", "b", at("10:05:00")),
                steal("crown", "c", at("10:35:00")),
            ],
            "crown",
            at("10:45:00"),
        )
        assert [hold.user_id for hold in holds] == ["b", "c", "a"]
        assert [hold.length for hold in holds] == [
            timedelta(minutes=30),
            timedelta(minutes=10),
            timedelta(minutes=5),
        ]

    def test_ignores_steals_after_now(self) -> None:
        holds = longest_holds(
            [
                steal("wizard", "a", at("10:00:00")),
                steal("wizard", "b", at("10:50:00")),
            ],
            "wizard",
            at("10:30:00"),
        )
        assert holds == [Hold(user_id="a", length=timedelta(minutes=30))]

    def test_measures_elapsed_time_across_shift_changes(self) -> None:
        # Two shift changes fall inside this hold; it is still one 90 minute hold.
        holds = longest_holds([steal("wizard", "a", at("10:30:00"))], "wizard", at("12:00:00"))
        assert holds == [Hold(user_id="a", length=timedelta(minutes=90))]


def mid_selfie(user_id: str, hat_id: HatId = "wizard", status: str = "confirmed") -> MidSelfieScore:
    return MidSelfieScore(hat_id=hat_id, user_id=user_id, stolen_at=at("10:30:00"), status=status)


def test_awards_the_mid_selfie_bonus_as_points_with_no_steal() -> None:
    scores = score_hats(SCHEDULE, [], at("10:45:00"), claims=[mid_selfie("ada")])

    assert scores.overall == [Tally(user_id="ada", steals=0, points=MID_SELFIE_POINTS)]
    assert scores.by_hat["wizard"] == [Tally(user_id="ada", steals=0, points=MID_SELFIE_POINTS)]
    assert scores.by_hat["crown"] == []


def test_adds_the_mid_selfie_bonus_to_a_thief_who_already_scored() -> None:
    steals = [Steal(hat_id="wizard", user_id="ada", stolen_at=at("10:30:00"))]

    scores = score_hats(SCHEDULE, steals, at("10:45:00"), claims=[mid_selfie("ada")])

    without = score_hats(SCHEDULE, steals, at("10:45:00"))
    assert scores.overall[0].steals == without.overall[0].steals
    assert scores.overall[0].points == without.overall[0].points + MID_SELFIE_POINTS
    assert scores.by_hat["wizard"][0].points == without.by_hat["wizard"][0].points + 2


def test_scores_only_provisional_and_confirmed_claims() -> None:
    claims = [
        mid_selfie("counts_provisional", status="provisional"),
        mid_selfie("counts_confirmed", status="confirmed"),
        mid_selfie("waiting", status="pending"),
        mid_selfie("refused", status="rejected"),
        mid_selfie("gated", status="rejected_gate"),
    ]

    scores = score_hats(SCHEDULE, [], at("10:45:00"), claims=claims)

    assert [tally.user_id for tally in scores.overall] == [
        "counts_provisional",
        "counts_confirmed",
    ]


def test_ignores_a_mid_selfie_claim_after_now() -> None:
    claims = [
        MidSelfieScore(hat_id="wizard", user_id="ada", stolen_at=at("11:30:00"), status="confirmed")
    ]

    assert score_hats(SCHEDULE, [], at("10:45:00"), claims=claims).overall == []


def test_counts_every_mid_selfie_claim_of_one_player() -> None:
    claims = [mid_selfie("ada"), mid_selfie("ada", hat_id="crown")]

    scores = score_hats(SCHEDULE, [], at("12:45:00"), claims=claims)

    assert scores.overall == [Tally(user_id="ada", steals=0, points=2 * MID_SELFIE_POINTS)]
    assert scores.by_hat["wizard"] == [Tally(user_id="ada", steals=0, points=MID_SELFIE_POINTS)]
    assert scores.by_hat["crown"] == [Tally(user_id="ada", steals=0, points=MID_SELFIE_POINTS)]
