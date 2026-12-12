"""Ported from port:src/lib/view.test.ts, plus the recent-steals section."""

import dataclasses
import json
from collections.abc import Mapping, Sequence
from datetime import datetime

from hat_tricks.hats import HAT_IDS
from hat_tricks.score import MID_SELFIE_POINTS, LeaderRow, MidSelfieScore, Steal
from hat_tricks.store.types import MidSelfieClaim, StealLogRow
from hat_tricks.timeutil import to_iso
from hat_tricks.view import (
    HatTricksView,
    HoldRow,
    PreviewData,
    PreviewOverrides,
    build_hat_tricks_view,
    build_mid_selfie_banners,
    build_recent_steals,
    mid_selfie_scores,
    preview_overrides,
    view_to_json,
)
from tests.logic.decoy_fixture import DECOY_JSON


def pacific(iso: str) -> datetime:
    return datetime.fromisoformat(f"{iso}-08:00")


def at(hhmm: str) -> datetime:
    return pacific(f"2020-01-01T{hhmm}:00")


RAW_SCHEDULE = json.dumps(
    [
        {
            "start": "2020-01-01T10:00:00-08:00",
            "end": "2020-01-01T11:00:00-08:00",
            "hats": ["wizard"],
        },
        {
            "start": "2020-01-01T11:00:00-08:00",
            "end": "2020-01-01T12:00:00-08:00",
            "hats": ["crown", "fuzzy"],
        },
        {
            "start": "2020-01-01T12:00:00-08:00",
            "end": "2020-01-01T13:00:00-08:00",
            "hats": ["tricorn"],
        },
        {
            "start": "2020-01-01T13:00:00-08:00",
            "end": "2020-01-01T14:00:00-08:00",
            "hats": ["saucer"],
        },
    ]
)

# A zero-hat shift between the wizard and crown shifts, and one at the end.
ZERO_HAT_RAW = json.dumps(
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
            "hats": ["crown"],
        },
        {
            "start": "2020-01-01T13:00:00-08:00",
            "end": "2020-01-01T14:00:00-08:00",
            "hats": [],
        },
    ]
)

WIZARD_STEAL = Steal(hat_id="wizard", user_id="u1", stolen_at=at("10:05"))

NAMES = {"u1": "Ada"}

# Every hat and hat name the browser must not be given off shift.
EVERY_HAT_SECRET = (
    "wizard",
    "crown",
    "fuzzy",
    "tricorn",
    "saucer",
    "slouch",
    "Wizard hat",
    "Spiked crown",
    "Sparkly fuzzy hat",
    "Tricorn",
    "Alien saucer",
    "Satin slouch hat",
    "/images/hat-tricks/",
)

_UNSET = object()


def build(
    now: datetime,
    *,
    raw_schedule: object = _UNSET,
    steals: Sequence[Steal] | None = None,
    names: Mapping[str, str] | None = None,
    on_schedule_error: list[Exception] | None = None,
) -> HatTricksView:
    return build_hat_tricks_view(
        raw_schedule=RAW_SCHEDULE if raw_schedule is _UNSET else raw_schedule,  # type: ignore[arg-type]
        steals=steals if steals is not None else [WIZARD_STEAL],
        names=names if names is not None else NAMES,
        now=now,
        on_schedule_error=None if on_schedule_error is None else on_schedule_error.append,
    )


class TestBuildHatTricksView:
    def test_reports_the_server_time(self) -> None:
        view = build(at("10:30"))
        assert view.now_iso == to_iso(at("10:30"))
        assert view.now_label == "Wed 10:30:00 AM"

    def test_shows_the_on_shift_hat_with_its_art_and_photo(self) -> None:
        view = build(at("10:30"))
        assert view.state.kind == "on"
        assert len(view.state.hats) == 1
        card = view.state.hats[0]
        assert card.id == "wizard"
        assert card.name == "Wizard hat"
        assert card.art == "/images/hat-tricks/wizard.svg"
        assert card.photo == "/images/hat-tricks/wizard.jpg"
        assert view.state.ends_at == to_iso(at("11:00"))
        assert view.state.ends_at_label == "Wed 11:00 AM"
        assert view.state.next_line == "The shift after that ends at Wed 12:00 PM"
        assert [board.id for board in view.per_hat] == ["wizard"]

    def test_names_the_following_shift_s_end_in_the_next_line(self) -> None:
        view = build(at("11:30"))
        assert view.state.kind == "on"
        assert view.state.next_line == "The shift after that ends at Wed 1:00 PM"
        assert [board.id for board in view.per_hat] == ["crown", "fuzzy"]

    def test_has_no_next_line_in_the_last_shift(self) -> None:
        view = build(at("13:30"))
        assert view.state.kind == "on"
        assert view.state.next_line is None

    def test_keeps_hats_that_are_not_on_shift_out_of_the_on_state_view(self) -> None:
        # The record holders section names off-shift hats by design, so it is
        # cut out here; it carries no time and no shift.
        serialized = view_to_json(dataclasses.replace(build(at("10:30")), records=()))
        for secret in (
            "crown",
            "fuzzy",
            "tricorn",
            "saucer",
            "slouch",
            "Spiked crown",
            "Sparkly fuzzy hat",
            "Tricorn",
            "Alien saucer",
            "Satin slouch hat",
        ):
            assert secret not in serialized

    def test_keeps_every_hat_out_of_the_off_state_view(self) -> None:
        view = build(at("09:30"))
        assert view.state.kind == "off"
        assert view.state.next_starts_at == to_iso(at("10:00"))
        assert view.state.next_starts_at_label == "Wed 10:00 AM"
        assert view.per_hat == ()

        serialized = view_to_json(view)
        for secret in EVERY_HAT_SECRET:
            assert secret not in serialized

    def test_lists_all_six_hats_once_the_weekend_is_done(self) -> None:
        view = build(at("14:00"))
        assert view.state.kind == "done"
        assert tuple(board.id for board in view.per_hat) == HAT_IDS
        assert "Spiked crown" in [board.name for board in view.per_hat]

    def test_falls_back_to_the_standing_tricorn_when_the_schedule_does_not_parse(
        self,
    ) -> None:
        errors: list[Exception] = []
        view = build(at("10:30"), raw_schedule="notjson", on_schedule_error=errors)
        assert len(errors) == 1
        assert view.state.kind == "standing"
        assert [hat.id for hat in view.state.hats] == ["tricorn"]
        assert view.state.hats[0].name == "Pirate tricorn"
        assert [board.id for board in view.per_hat] == ["tricorn"]
        assert view.overall == (LeaderRow(rank=1, user_id="u1", name="Ada", steals=1, points=5),)

    def test_shows_only_the_standing_tricorn_when_the_schedule_is_unset(self) -> None:
        errors: list[Exception] = []
        view = build(at("10:30"), raw_schedule=None, on_schedule_error=errors)
        assert errors == []
        assert view.state.kind == "standing"
        assert [hat.id for hat in view.state.hats] == ["tricorn"]
        # Again without the record holders, which name the other five hats.
        assert "wizard" not in view_to_json(dataclasses.replace(view, records=()))

    def test_names_the_last_thief_of_a_hat(self) -> None:
        view = build(at("10:30"))
        assert view.state.kind == "on"
        last_stolen = view.state.hats[0].last_stolen
        assert last_stolen is not None
        assert last_stolen.name == "Ada"
        assert last_stolen.at_label == "Wed 10:05 AM"

    def test_has_no_last_thief_for_a_hat_nobody_has_stolen(self) -> None:
        view = build(at("10:30"), steals=[])
        assert view.state.kind == "on"
        assert view.state.hats[0].last_stolen is None

    def test_ranks_the_per_hat_leaderboard(self) -> None:
        steals = [
            WIZARD_STEAL,
            Steal(hat_id="wizard", user_id="u2", stolen_at=at("10:40")),
        ]
        view = build(at("10:50"), steals=steals, names={"u1": "Ada", "u2": "Bo"})
        assert view.per_hat[0].name == "Wizard hat"
        assert view.per_hat[0].rows == (
            LeaderRow(rank=1, user_id="u1", name="Ada", steals=1, points=5),
            LeaderRow(rank=1, user_id="u2", name="Bo", steals=1, points=5),
        )

    def test_renders_a_zero_hat_current_shift_as_off_with_the_next_shift_that_has_hats(
        self,
    ) -> None:
        view = build(at("11:30"), raw_schedule=ZERO_HAT_RAW)
        assert view.state.kind == "off"
        assert view.state.next_starts_at == to_iso(at("12:00"))
        assert view.state.next_starts_at_label == "Wed 12:00 PM"
        assert view.per_hat == ()

    def test_keeps_every_hat_out_of_a_zero_hat_shift_s_view(self) -> None:
        serialized = view_to_json(build(at("11:30"), raw_schedule=ZERO_HAT_RAW))
        for secret in EVERY_HAT_SECRET:
            assert secret not in serialized

    def test_names_the_break_when_the_following_shift_has_no_hats(self) -> None:
        view = build(at("10:30"), raw_schedule=ZERO_HAT_RAW)
        assert view.state.kind == "on"
        assert view.state.ends_at == to_iso(at("11:00"))
        assert (
            view.state.next_line
            == "A shift break starts at Wed 11:00 AM and will end at Wed 12:00 PM"
        )
        serialized = view_to_json(view)
        # Neither the hatless shift's end nor the crown shift's end is given out.
        for hidden in (at("12:00"), at("13:00")):
            assert to_iso(hidden) not in serialized
        assert "1:00 PM" not in serialized

    def test_has_no_next_line_when_no_later_shift_has_hats(self) -> None:
        raw = json.dumps(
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
            ]
        )
        view = build(at("10:30"), raw_schedule=raw)
        assert view.state.kind == "on"
        assert view.state.next_line is None
        serialized = view_to_json(view)
        assert to_iso(at("12:00")) not in serialized
        assert "12:00 PM" not in serialized

    def test_renders_a_trailing_zero_hat_shift_as_done(self) -> None:
        view = build(at("13:30"), raw_schedule=ZERO_HAT_RAW)
        assert view.state.kind == "done"
        assert tuple(board.id for board in view.per_hat) == HAT_IDS


class TestBuildHatTricksViewOnTheDecoyWeekend:
    @staticmethod
    def decoy(now: datetime) -> HatTricksView:
        return build_hat_tricks_view(
            raw_schedule=DECOY_JSON,
            steals=[
                Steal(
                    hat_id="crown",
                    user_id="u1",
                    stolen_at=pacific("2020-01-03T12:00:00"),
                )
            ],
            names=NAMES,
            now=now,
        )

    def test_is_off_before_the_first_shift_and_names_no_hat(self) -> None:
        view = self.decoy(pacific("2020-01-03T13:00:00"))
        assert view.state.kind == "off"
        assert view.state.next_starts_at_label == "Fri 2:00 PM"
        assert view.per_hat == ()

        serialized = view_to_json(view)
        assert "wizard" not in serialized
        assert "Wizard hat" not in serialized

    def test_reads_the_short_sunday_shifts(self) -> None:
        view = self.decoy(pacific("2020-01-05T09:10:00"))
        assert view.state.kind == "on"
        assert view.state.ends_at_label == "Sun 9:20 AM"
        assert view.state.next_line == "The shift after that ends at Sun 9:40 AM"


class TestPreviewOverrides:
    everything: dict[str, str | Sequence[str]] = {
        "schedule": RAW_SCHEDULE,
        "now": "2020-01-01T10:30:00-08:00",
        "steals": json.dumps(
            [{"hatId": "wizard", "userId": "u1", "stolenAt": "2020-01-01T10:05:00-08:00"}]
        ),
        "names": json.dumps({"u1": "Ada"}),
    }

    def test_is_off_in_production(self) -> None:
        assert preview_overrides(self.everything, "production") is None

    def test_is_on_in_preview_and_in_local_development(self) -> None:
        assert preview_overrides({"schedule": "[]"}, "preview") == PreviewOverrides(
            raw_schedule="[]"
        )
        assert preview_overrides({"schedule": "[]"}, None) == PreviewOverrides(raw_schedule="[]")

    def test_ignores_every_parameter_without_a_schedule(self) -> None:
        params: dict[str, str | Sequence[str]] = {
            "now": self.everything["now"],
            "steals": self.everything["steals"],
        }
        assert preview_overrides(params, "preview") is None

    def test_returns_only_the_schedule_when_nothing_else_is_given(self) -> None:
        assert preview_overrides({"schedule": RAW_SCHEDULE}, "preview") == PreviewOverrides(
            raw_schedule=RAW_SCHEDULE
        )

    def test_takes_the_first_value_of_a_repeated_parameter(self) -> None:
        overrides = preview_overrides({"schedule": ["[]", "notjson"]}, "preview")
        assert overrides == PreviewOverrides(raw_schedule="[]")

    def test_takes_a_valid_now_and_drops_an_invalid_one(self) -> None:
        overrides = preview_overrides(self.everything, "preview")
        assert overrides is not None and overrides.now == at("10:30")
        dropped = preview_overrides({"schedule": RAW_SCHEDULE, "now": "not a time"}, "preview")
        assert dropped == PreviewOverrides(raw_schedule=RAW_SCHEDULE)

    def test_parses_steals_and_names(self) -> None:
        overrides = preview_overrides(self.everything, "preview")
        assert overrides is not None
        assert overrides.data == PreviewData(
            steals=(Steal(hat_id="wizard", user_id="u1", stolen_at=at("10:05")),),
            names={"u1": "Ada"},
        )

    def test_drops_steals_with_an_unknown_hat_id_or_an_invalid_time(self) -> None:
        steals = json.dumps(
            [
                {
                    "hatId": "beanie",
                    "userId": "u1",
                    "stolenAt": "2020-01-01T10:05:00-08:00",
                },
                {"hatId": "wizard", "userId": "u2", "stolenAt": "whenever"},
                {
                    "hatId": "wizard",
                    "userId": "u3",
                    "stolenAt": "2020-01-01T10:06:00-08:00",
                },
            ]
        )
        overrides = preview_overrides({"schedule": RAW_SCHEDULE, "steals": steals}, "preview")
        assert overrides is not None and overrides.data is not None
        assert overrides.data.steals == (
            Steal(hat_id="wizard", user_id="u3", stolen_at=at("10:06")),
        )

    def test_gives_an_empty_list_for_malformed_steals_and_an_empty_map_for_malformed_names(
        self,
    ) -> None:
        overrides = preview_overrides(
            {"schedule": RAW_SCHEDULE, "steals": "notjson", "names": "notjson"},
            "preview",
        )
        assert overrides is not None
        assert overrides.data == PreviewData(steals=(), names={})

    def test_gives_an_empty_map_when_names_is_missing(self) -> None:
        overrides = preview_overrides(
            {"schedule": RAW_SCHEDULE, "steals": self.everything["steals"]}, "preview"
        )
        assert overrides is not None and overrides.data is not None
        assert overrides.data.names == {}
        assert len(overrides.data.steals) == 1

    def test_leaves_data_unset_when_no_steals_parameter_is_given(self) -> None:
        overrides = preview_overrides(
            {"schedule": RAW_SCHEDULE, "names": self.everything["names"]}, "preview"
        )
        assert overrides is not None and overrides.data is None


def log_row(
    row_id: str,
    hat_id: str = "wizard",
    *,
    thief: str = "Ada",
    stolen_at: datetime | None = None,
    photo_id: str | None = "0" * 32,
) -> StealLogRow:
    return StealLogRow(
        id=row_id,
        hat_id=hat_id,  # type: ignore[arg-type]
        person_id=f"p-{row_id}",
        thief=thief,
        stolen_at=stolen_at if stolen_at is not None else at("10:05"),
        recorded_by="Ada",
        photo_id=photo_id,
    )


class TestBuildRecentSteals:
    def test_lists_newest_first_up_to_the_limit(self) -> None:
        rows = [
            log_row(str(index), stolen_at=at("10:00") - (index * (at("10:01") - at("10:00"))))
            for index in range(20)
        ]
        recent = build_recent_steals(rows, at("11:00"), limit=12)
        assert len(recent) == 12
        assert [view.id for view in recent] == [str(index) for index in range(12)]

    def test_skips_steals_after_now(self) -> None:
        rows = [
            log_row("future", stolen_at=at("12:00")),
            log_row("past", stolen_at=at("10:00")),
        ]
        recent = build_recent_steals(rows, at("11:00"))
        assert [view.id for view in recent] == ["past"]

    def test_uses_the_photo_url_when_there_is_a_photo(self) -> None:
        photo_id = "a" * 32
        recent = build_recent_steals([log_row("1", photo_id=photo_id)], at("11:00"))
        assert recent[0].image == f"/photos/{photo_id}.jpg"
        assert recent[0].has_photo is True
        assert recent[0].hat_name == "Wizard hat"
        assert recent[0].at_label == "Wed 10:05 AM"

    def test_uses_the_hat_art_when_there_is_no_photo(self) -> None:
        recent = build_recent_steals([log_row("1", "crown", photo_id=None)], at("11:00"))
        assert recent[0].image == "/images/hat-tricks/crown.svg"
        assert recent[0].has_photo is False

    def test_uses_public_names(self) -> None:
        rows = [log_row("1", thief="  Ada  "), log_row("2", thief="")]
        recent = build_recent_steals(rows, at("11:00"))
        assert [view.thief for view in recent] == ["Ada", "Someone"]


class TestLongestHoldsInTheView:
    def test_lists_the_longest_holds_under_an_on_shift_hat(self) -> None:
        view = build(
            at("10:50"),
            steals=[
                WIZARD_STEAL,
                Steal(hat_id="wizard", user_id="u2", stolen_at=at("10:15")),
            ],
            names={"u1": "Ada", "u2": "Bo"},
        )
        assert view.per_hat[0].id == "wizard"
        assert view.per_hat[0].holds == (
            HoldRow(user_id="u2", name="Bo", length_label="35m"),
            HoldRow(user_id="u1", name="Ada", length_label="10m"),
        )

    def test_runs_the_current_holder_s_hold_to_now_across_a_shift_change(self) -> None:
        # Stolen at 10:05, while the crown was off shift, and still held at 11:30.
        steals = [Steal(hat_id="crown", user_id="u1", stolen_at=at("10:05"))]
        view = build(at("11:30"), steals=steals)
        crown = next(board for board in view.per_hat if board.id == "crown")
        assert crown.holds == (HoldRow(user_id="u1", name="Ada", length_label="1h 25m"),)

    def test_lists_at_most_three_holds(self) -> None:
        steals = [
            Steal(hat_id="wizard", user_id=f"u{index}", stolen_at=at(f"10:{index:02d}"))
            for index in range(1, 6)
        ]
        view = build(at("10:50"), steals=steals, names={})
        assert len(view.per_hat[0].holds) == 3
        assert [row.name for row in view.per_hat[0].holds] == ["Unknown"] * 3

    def test_has_no_holds_for_a_hat_nobody_has_stolen(self) -> None:
        view = build(at("10:30"), steals=[])
        assert view.per_hat[0].holds == ()


class TestRecordHolders:
    def test_names_every_hat_that_is_not_on_shift(self) -> None:
        view = build(at("10:30"))
        assert [record.id for record in view.records] == [
            "saucer",
            "fuzzy",
            "slouch",
            "tricorn",
            "crown",
        ]
        assert view.records[0].name == "Alien saucer"

    def test_leaves_out_the_hats_that_are_on_shift(self) -> None:
        view = build(at("11:30"))
        ids = [record.id for record in view.records]
        assert "crown" not in ids
        assert "fuzzy" not in ids
        assert "wizard" in ids

    def test_gives_the_top_row_of_an_off_shift_hat_s_leaderboard(self) -> None:
        # Bo steals first and Ada takes the crown off Bo before the 10:00
        # change, so Ada is the only record holder. Issue #3 pays Ada nothing
        # for the break, because Bo's hold covered no shift change.
        steals = [
            Steal(hat_id="crown", user_id="u2", stolen_at=at("09:00")),
            Steal(hat_id="crown", user_id="u1", stolen_at=at("09:30")),
        ]
        view = build(at("10:30"), steals=steals, names={"u1": "Ada", "u2": "Bo"})
        crown = next(record for record in view.records if record.id == "crown")
        assert crown.rows == (LeaderRow(rank=1, user_id="u1", name="Ada", steals=1, points=6),)

    def test_lists_tied_record_holders_together(self) -> None:
        steals = [
            Steal(hat_id="crown", user_id="u1", stolen_at=at("10:10")),
            Steal(hat_id="crown", user_id="u2", stolen_at=at("10:15")),
        ]
        view = build(at("10:30"), steals=steals, names={"u1": "Ada", "u2": "Bo"})
        crown = next(record for record in view.records if record.id == "crown")
        assert [row.name for row in crown.rows] == ["Ada", "Bo"]
        assert {row.points for row in crown.rows} == {5}

    def test_has_no_rows_for_a_hat_with_no_steals(self) -> None:
        view = build(at("10:30"))
        assert next(record for record in view.records if record.id == "crown").rows == ()

    def test_names_no_hat_at_all_when_no_hat_is_on_shift(self) -> None:
        assert build(at("09:30")).records == ()
        assert build(at("11:30"), raw_schedule=ZERO_HAT_RAW).records == ()

    def test_names_no_hat_once_the_weekend_is_done(self) -> None:
        # Every hat already has a full leaderboard in the done state.
        assert build(at("14:00")).records == ()

    def test_names_the_five_hats_the_standing_tricorn_leaves_out(self) -> None:
        view = build(at("10:30"), raw_schedule=None)
        assert [record.id for record in view.records] == [
            "wizard",
            "saucer",
            "fuzzy",
            "slouch",
            "crown",
        ]


class TestHoldsAfterTheWeekend:
    def test_stops_a_hold_at_the_end_of_the_last_shift(self) -> None:
        # The wizard was stolen at 10:05 and never stolen again. An hour after
        # the weekend ended, the record is still the 3h 55m to the 14:00 end.
        view = build(at("15:00"))
        assert view.state.kind == "done"
        wizard = next(board for board in view.per_hat if board.id == "wizard")
        assert wizard.holds == (HoldRow(user_id="u1", name="Ada", length_label="3h 55m"),)

    def test_keeps_running_a_hold_to_now_without_a_schedule(self) -> None:
        # The standing tricorn has no last shift to stop at, so its hold runs
        # to the clock as always.
        steals = [Steal(hat_id="tricorn", user_id="u1", stolen_at=at("10:05"))]
        view = build(at("15:00"), raw_schedule=None, steals=steals)
        assert view.state.kind == "standing"
        tricorn = next(board for board in view.per_hat if board.id == "tricorn")
        assert tricorn.holds == (HoldRow(user_id="u1", name="Ada", length_label="4h 55m"),)


def claim(
    claim_id: str,
    steal_id: str,
    *,
    victim: str | None = "victim",
    status: str = "pending",
) -> MidSelfieClaim:
    return MidSelfieClaim(
        id=claim_id,
        steal_id=steal_id,
        victim_person_id=victim,
        status=status,  # type: ignore[arg-type]
        classifier_verdict="skipped",
        decided_by="gate",
        decided_at=at("10:30"),
    )


class TestMidSelfieScores:
    def test_takes_the_hat_and_thief_from_the_steal_log(self) -> None:
        rows = [log_row("s1", "crown", stolen_at=at("10:20"))]

        scores = mid_selfie_scores([claim("c1", "s1", status="confirmed")], rows)

        assert scores == (
            MidSelfieScore(
                hat_id="crown", user_id="p-s1", stolen_at=at("10:20"), status="confirmed"
            ),
        )

    def test_leaves_out_a_claim_whose_steal_is_gone(self) -> None:
        assert mid_selfie_scores([claim("c1", "missing")], [log_row("s1")]) == ()


class TestMidSelfieBanners:
    def test_asks_the_victim_about_an_unanswered_claim(self) -> None:
        rows = [log_row("s1", "crown", thief="Grace")]

        banners = build_mid_selfie_banners([claim("c1", "s1")], rows, "victim")

        assert len(banners) == 1
        assert banners[0].claim_id == "c1"
        assert banners[0].thief == "Grace"
        assert banners[0].hat_name == "Spiked crown"
        assert (
            banners[0].question
            == "Did Grace take the Spiked crown while you were taking your selfie?"
        )

    def test_asks_about_a_provisional_claim_too(self) -> None:
        banners = build_mid_selfie_banners(
            [claim("c1", "s1", status="provisional")], [log_row("s1")], "victim"
        )
        assert [banner.claim_id for banner in banners] == ["c1"]

    def test_says_nothing_to_anyone_else(self) -> None:
        rows = [log_row("s1")]
        claims = [claim("c1", "s1")]

        assert build_mid_selfie_banners(claims, rows, None) == ()
        assert build_mid_selfie_banners(claims, rows, "someone-else") == ()

    def test_says_nothing_about_a_settled_claim(self) -> None:
        rows = [log_row("s1")]
        for status in ("confirmed", "rejected", "rejected_gate"):
            claims = [claim("c1", "s1", status=status)]
            assert build_mid_selfie_banners(claims, rows, "victim") == ()

    def test_keeps_the_order_of_the_claims(self) -> None:
        rows = [log_row("s1"), log_row("s2")]
        claims = [claim("c2", "s2"), claim("c1", "s1")]

        banners = build_mid_selfie_banners(claims, rows, "victim")

        assert [banner.claim_id for banner in banners] == ["c2", "c1"]


def test_the_view_scores_the_mid_selfie_claims() -> None:
    steals = [Steal(hat_id="wizard", user_id="p-s1", stolen_at=at("10:05"))]
    rows = [log_row("s1", "wizard", stolen_at=at("10:05"))]
    claims = mid_selfie_scores([claim("c1", "s1", status="confirmed")], rows)

    view = build_hat_tricks_view(
        raw_schedule=RAW_SCHEDULE,
        steals=steals,
        names={"p-s1": "Ada"},
        now=at("10:30"),
        claims=claims,
    )
    without = build_hat_tricks_view(
        raw_schedule=RAW_SCHEDULE, steals=steals, names={"p-s1": "Ada"}, now=at("10:30")
    )

    assert view.overall[0].points == without.overall[0].points + MID_SELFIE_POINTS
    assert view.overall[0].steals == without.overall[0].steals
