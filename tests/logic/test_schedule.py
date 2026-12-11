"""Ported from port:src/lib/schedule.test.ts, plus cases for zero-hat shifts."""

import json
from datetime import datetime

import pytest

from hat_tricks.hats import HATS, HatCatalog, hat_for
from hat_tricks.schedule import (
    DraftRow,
    Schedule,
    ScheduleDraft,
    ScheduleParseError,
    add_shift,
    current_shift,
    draft_from_schedule,
    draft_to_json,
    is_off_shift,
    next_shift,
    parse_schedule,
    shift_changes_between,
    shift_state,
    stealable_hats,
)
from hat_tricks.timeutil import to_iso
from tests.logic.decoy_fixture import DECOY_JSON

# A catalog with one added hat, for the parser and the draft.
WITH_SOMBRERO = HatCatalog(hats=(*HATS, hat_for("sombrero", "Woven sombrero", "c" * 32)))


def shift(start: str, end: str, hats: list[str]) -> dict[str, object]:
    """A shift on 2020-01-01 at offset -08:00, from "HH:MM" strings."""
    return {
        "start": f"2020-01-01T{start}:00-08:00",
        "end": f"2020-01-01T{end}:00-08:00",
        "hats": hats,
    }


def at(hhmm: str) -> datetime:
    return datetime.fromisoformat(f"2020-01-01T{hhmm}:00-08:00")


def pacific(iso: str) -> datetime:
    return datetime.fromisoformat(f"{iso}-08:00")


def parsed(*shifts: dict[str, object]) -> Schedule:
    return parse_schedule(json.dumps(list(shifts)))


# A day with two zero-hat shifts in the middle and one at the end.
ZERO_HAT_SCHEDULE: Schedule = parsed(
    shift("10:00", "11:00", ["wizard"]),
    shift("11:00", "12:00", []),
    shift("12:00", "13:00", ["crown"]),
    shift("13:00", "14:00", []),
)


class TestParseSchedule:
    def test_parses_a_two_shift_value(self) -> None:
        schedule = parsed(
            shift("10:00", "11:00", ["wizard"]),
            shift("11:00", "12:40", ["crown", "fuzzy"]),
        )
        assert len(schedule) == 2
        assert to_iso(schedule[0].start) == "2020-01-01T18:00:00.000Z"
        assert to_iso(schedule[0].end) == "2020-01-01T19:00:00.000Z"
        assert schedule[0].hats == ("wizard",)
        assert to_iso(schedule[1].end) == "2020-01-01T20:40:00.000Z"
        assert schedule[1].hats == ("crown", "fuzzy")

    def test_treats_absent_and_blank_values_as_an_empty_schedule(self) -> None:
        assert parse_schedule(None) == ()
        assert parse_schedule("") == ()
        assert parse_schedule("   ") == ()
        assert parse_schedule("[]") == ()

    def test_ignores_unknown_keys_on_an_entry(self) -> None:
        entry = shift("10:00", "11:00", ["wizard"]) | {"note": "ignore me"}
        assert len(parse_schedule(json.dumps([entry]))) == 1

    def test_accepts_a_valid_leap_day(self) -> None:
        raw = json.dumps(
            [
                {
                    "start": "2020-02-29T10:00:00-08:00",
                    "end": "2020-02-29T11:00:00-08:00",
                    "hats": ["wizard"],
                }
            ]
        )
        assert len(parse_schedule(raw)) == 1

    def test_rejects_malformed_json(self) -> None:
        with pytest.raises(ScheduleParseError):
            parse_schedule("notjson")

    def test_rejects_a_non_array_top_level(self) -> None:
        with pytest.raises(ScheduleParseError):
            parse_schedule('{"start":"x"}')

    def test_rejects_an_entry_that_is_not_an_object(self) -> None:
        with pytest.raises(ScheduleParseError):
            parse_schedule("[3]")

    def test_rejects_an_unknown_hat_id_and_names_it(self) -> None:
        with pytest.raises(ScheduleParseError, match="beanie"):
            parsed(shift("10:00", "11:00", ["beanie"]))

    def test_accepts_a_hat_id_a_given_catalog_has(self) -> None:
        raw = json.dumps([shift("10:00", "11:00", ["sombrero"])])
        with pytest.raises(ScheduleParseError, match="sombrero"):
            parse_schedule(raw)
        schedule = parse_schedule(raw, WITH_SOMBRERO)
        assert schedule[0].hats == ("sombrero",)

    def test_still_rejects_an_unknown_hat_id_with_a_given_catalog(self) -> None:
        raw = json.dumps([shift("10:00", "11:00", ["beanie"])])
        with pytest.raises(ScheduleParseError, match="beanie"):
            parse_schedule(raw, WITH_SOMBRERO)

    def test_rejects_duplicate_hats(self) -> None:
        with pytest.raises(ScheduleParseError, match="duplicate hat id: wizard"):
            parsed(shift("10:00", "11:00", ["wizard", "wizard"]))

    def test_accepts_a_shift_with_no_hats(self) -> None:
        schedule = parsed(shift("10:00", "11:00", []))
        assert schedule[0].hats == ()

    def test_accepts_three_to_six_hats_on_one_shift(self) -> None:
        three = parsed(shift("10:00", "11:00", ["wizard", "crown", "fuzzy"]))
        assert three[0].hats == ("wizard", "crown", "fuzzy")
        all_six = ["wizard", "saucer", "fuzzy", "slouch", "tricorn", "crown"]
        six = parsed(shift("10:00", "11:00", all_six))
        assert six[0].hats == tuple(all_six)

    def test_rejects_overlapping_gapped_and_out_of_order_shifts(self) -> None:
        with pytest.raises(ScheduleParseError):
            parsed(
                shift("10:00", "11:00", ["wizard"]),
                shift("10:30", "12:00", ["crown"]),
            )
        with pytest.raises(ScheduleParseError, match="contiguous"):
            parsed(
                shift("10:00", "11:00", ["wizard"]),
                shift("11:30", "12:00", ["crown"]),
            )
        with pytest.raises(ScheduleParseError):
            parsed(
                shift("12:00", "13:00", ["wizard"]),
                shift("10:00", "11:00", ["crown"]),
            )

    def test_rejects_end_equal_to_start(self) -> None:
        with pytest.raises(ScheduleParseError, match="end must be after start"):
            parsed(shift("10:00", "10:00", ["wizard"]))

    def test_rejects_timestamps_without_an_offset(self) -> None:
        raw = json.dumps(
            [
                {
                    "start": "2020-01-01T10:00:00",
                    "end": "2020-01-01T11:00:00",
                    "hats": ["wizard"],
                }
            ]
        )
        with pytest.raises(ScheduleParseError):
            parse_schedule(raw)

    @pytest.mark.parametrize(
        "start",
        [
            "2020-02-30T10:00:00-08:00",
            "2021-02-29T10:00:00-08:00",
            "2020-01-01T25:00:00-08:00",
            "2020-01-01T10:60:00-08:00",
            "2020-01-01T10:00:00+25:00",
        ],
    )
    def test_rejects_calendar_invalid_timestamps_and_out_of_range_offsets(self, start: str) -> None:
        raw = json.dumps([{"start": start, "end": "2020-12-31T11:00:00-08:00", "hats": ["wizard"]}])
        with pytest.raises(ScheduleParseError):
            parse_schedule(raw)

    def test_names_the_failing_entry_by_its_1_based_position(self) -> None:
        raw = json.dumps(
            [
                shift("10:00", "11:00", ["wizard"]),
                shift("11:00", "12:00", ["beanie"]),
            ]
        )
        with pytest.raises(ScheduleParseError, match=r"^shift 2: "):
            parse_schedule(raw)


class TestCurrentShiftAndNextShift:
    schedule: Schedule = parsed(
        shift("10:00", "11:00", ["wizard"]),
        shift("11:00", "12:00", ["crown"]),
        shift("12:00", "13:00", ["fuzzy"]),
    )

    def test_finds_the_shift_containing_now(self) -> None:
        found = current_shift(self.schedule, at("10:30"))
        assert found is not None and found.hats == ("wizard",)

    def test_returns_null_before_the_first_shift_and_after_the_last(self) -> None:
        assert current_shift(self.schedule, at("09:00")) is None
        assert current_shift(self.schedule, at("13:30")) is None

    def test_counts_a_shift_s_exact_start_as_current(self) -> None:
        found = current_shift(self.schedule, at("10:00"))
        assert found is not None and found.hats == ("wizard",)

    def test_treats_an_exact_end_that_is_the_next_start_as_the_next_shift(self) -> None:
        found = current_shift(self.schedule, at("11:00"))
        assert found is not None and found.hats == ("crown",)

    def test_returns_null_at_the_last_end(self) -> None:
        assert current_shift(self.schedule, at("13:00")) is None

    def test_finds_the_first_shift_starting_at_or_after_now(self) -> None:
        def hats(when: str) -> tuple[str, ...] | None:
            found = next_shift(self.schedule, at(when))
            return None if found is None else found.hats

        assert hats("09:00") == ("wizard",)
        assert hats("11:30") == ("fuzzy",)
        assert hats("12:00") == ("fuzzy",)
        assert hats("12:30") is None


class TestShiftState:
    back_to_back: Schedule = parsed(
        shift("10:00", "11:00", ["wizard"]),
        shift("11:00", "12:00", ["crown"]),
    )

    def test_is_a_standing_tricorn_shift_for_an_empty_schedule(self) -> None:
        state = shift_state((), at("10:30"))
        assert state.kind == "standing"
        assert state.hats == ("tricorn",)

    def test_is_on_with_the_next_shift_s_end(self) -> None:
        state = shift_state(self.back_to_back, at("10:30"))
        assert state.kind == "on"
        assert state.hats == ("wizard",)
        assert state.ends_at == at("11:00")
        assert state.next_ends_at == at("12:00")

    def test_is_on_with_no_next_shift_in_the_last_shift(self) -> None:
        state = shift_state(self.back_to_back, at("11:30"))
        assert state.kind == "on"
        assert state.hats == ("crown",)
        assert state.ends_at == at("12:00")
        assert state.next_ends_at is None

    def test_is_off_before_the_first_shift(self) -> None:
        state = shift_state(self.back_to_back, at("09:00"))
        assert state.kind == "off"
        assert state.next_starts_at == at("10:00")

    def test_is_done_at_and_after_the_last_end(self) -> None:
        assert shift_state(self.back_to_back, at("12:00")).kind == "done"
        assert shift_state(self.back_to_back, at("20:00")).kind == "done"

    def test_is_off_during_a_zero_hat_shift_naming_the_next_shift_with_hats(self) -> None:
        state = shift_state(ZERO_HAT_SCHEDULE, at("11:30"))
        assert state.kind == "off"
        assert state.next_starts_at == at("12:00")

    def test_is_off_at_the_exact_start_of_a_zero_hat_shift(self) -> None:
        state = shift_state(ZERO_HAT_SCHEDULE, at("11:00"))
        assert state.kind == "off"
        assert state.next_starts_at == at("12:00")

    def test_is_done_during_a_trailing_zero_hat_shift(self) -> None:
        assert shift_state(ZERO_HAT_SCHEDULE, at("13:30")).kind == "done"

    def test_is_on_with_the_next_start_with_hats_after_a_following_zero_hat_shift(
        self,
    ) -> None:
        state = shift_state(ZERO_HAT_SCHEDULE, at("10:30"))
        assert state.kind == "on"
        assert state.ends_at == at("11:00")
        assert state.next_ends_at is None
        assert state.next_hats_start == at("12:00")

    def test_is_on_with_no_next_instant_when_no_later_shift_has_hats(self) -> None:
        schedule = parsed(
            shift("10:00", "11:00", ["wizard"]),
            shift("11:00", "12:00", []),
        )
        state = shift_state(schedule, at("10:30"))
        assert state.kind == "on"
        assert state.next_ends_at is None
        assert state.next_hats_start is None

    def test_gives_no_next_start_when_the_following_shift_has_hats(self) -> None:
        state = shift_state(self.back_to_back, at("10:30"))
        assert state.next_ends_at == at("12:00")
        assert state.next_hats_start is None

    def test_skips_leading_zero_hat_shifts_when_naming_the_next_start(self) -> None:
        schedule = parsed(
            shift("09:00", "10:00", []),
            shift("10:00", "11:00", ["wizard"]),
        )
        for when in ("08:00", "09:30"):
            state = shift_state(schedule, at(when))
            assert state.kind == "off"
            assert state.next_starts_at == at("10:00")

    def test_is_done_when_no_shift_has_hats(self) -> None:
        schedule = parsed(shift("10:00", "11:00", []), shift("11:00", "12:00", []))
        for when in ("09:00", "10:30", "12:30"):
            assert shift_state(schedule, at(when)).kind == "done"


class TestStealableHats:
    schedule: Schedule = parsed(
        shift("10:00", "11:00", ["wizard"]),
        shift("11:00", "12:00", []),
        shift("12:00", "13:00", ["crown", "fuzzy"]),
    )

    def test_is_the_standing_tricorn_for_an_empty_schedule(self) -> None:
        assert stealable_hats((), at("10:30")) == ("tricorn",)

    def test_is_the_current_shift_s_hats(self) -> None:
        assert stealable_hats(self.schedule, at("10:30")) == ("wizard",)
        assert stealable_hats(self.schedule, at("12:30")) == ("crown", "fuzzy")

    def test_is_empty_during_a_zero_hat_shift(self) -> None:
        assert stealable_hats(self.schedule, at("11:30")) == ()

    def test_is_empty_between_and_after_shifts(self) -> None:
        assert stealable_hats(self.schedule, at("09:00")) == ()
        assert stealable_hats(self.schedule, at("13:00")) == ()

    def test_is_off_shift_is_the_negation(self) -> None:
        assert is_off_shift(self.schedule, "wizard", at("10:30")) is False
        assert is_off_shift(self.schedule, "crown", at("10:30")) is True
        for hat_id in ("wizard", "saucer", "fuzzy", "slouch", "tricorn", "crown"):
            assert is_off_shift(self.schedule, hat_id, at("11:30")) is True
        assert is_off_shift((), "tricorn", at("11:30")) is False


class TestShiftChangesBetween:
    schedule: Schedule = parsed(
        shift("10:00", "11:00", ["wizard"]),
        shift("11:00", "12:00", ["crown"]),
        shift("12:00", "13:00", ["fuzzy"]),
    )

    def test_counts_a_shared_instant_between_back_to_back_shifts_once(self) -> None:
        assert len(shift_changes_between(self.schedule, at("10:30"), at("11:30"))) == 1

    def test_excludes_from_and_includes_to_by_default(self) -> None:
        assert shift_changes_between(self.schedule, at("10:00"), at("12:00")) == [
            at("11:00"),
            at("12:00"),
        ]

    def test_can_close_from_and_open_to(self) -> None:
        changes = shift_changes_between(
            self.schedule, at("10:00"), at("12:00"), from_bound="closed", to_bound="open"
        )
        assert changes == [at("10:00"), at("11:00")]

    def test_can_close_both_ends(self) -> None:
        changes = shift_changes_between(
            self.schedule, at("10:00"), at("12:00"), from_bound="closed", to_bound="closed"
        )
        assert changes == [at("10:00"), at("11:00"), at("12:00")]

    def test_returns_nothing_when_from_is_after_to_or_the_schedule_is_empty(self) -> None:
        assert shift_changes_between(self.schedule, at("13:00"), at("11:00")) == []
        assert shift_changes_between((), at("10:00"), at("20:00")) == []

    def test_ignores_the_boundaries_of_zero_hat_shifts(self) -> None:
        schedule = parsed(
            shift("10:00", "11:00", ["wizard"]),
            shift("11:00", "12:00", []),
            shift("12:00", "13:00", []),
            shift("13:00", "14:00", ["crown"]),
            shift("14:00", "15:00", []),
        )
        changes = shift_changes_between(
            schedule, at("00:00"), at("23:00"), from_bound="closed", to_bound="closed"
        )
        assert changes == [at("10:00"), at("11:00"), at("13:00"), at("14:00")]


class TestTheDecoyWeekend:
    schedule: Schedule = parse_schedule(DECOY_JSON)

    def test_parses_to_23_shifts(self) -> None:
        assert len(self.schedule) == 23

    def test_has_24_shift_changes_across_the_weekend(self) -> None:
        changes = shift_changes_between(
            self.schedule,
            pacific("2020-01-03T13:00:00"),
            pacific("2020-01-05T13:00:00"),
        )
        assert len(changes) == 24

    def test_is_on_the_overnight_shift_at_sat_03_00(self) -> None:
        state = shift_state(self.schedule, pacific("2020-01-04T03:00:00"))
        assert state.kind == "on"
        assert state.ends_at == pacific("2020-01-04T08:00:00")
        assert state.next_ends_at == pacific("2020-01-04T10:00:00")

    def test_is_off_before_the_first_shift_on_friday(self) -> None:
        state = shift_state(self.schedule, pacific("2020-01-03T13:00:00"))
        assert state.kind == "off"
        assert state.next_starts_at == pacific("2020-01-03T14:00:00")

    def test_is_on_the_last_shift_at_sun_12_50_and_done_at_sun_13_00(self) -> None:
        state = shift_state(self.schedule, pacific("2020-01-05T12:50:00"))
        assert state.kind == "on"
        assert state.next_ends_at is None
        assert shift_state(self.schedule, pacific("2020-01-05T13:00:00")).kind == "done"

    def test_rotates_the_hats_and_puts_two_hats_on_every_third_shift(self) -> None:
        assert self.schedule[0].hats == ("wizard",)
        assert self.schedule[2].hats == ("fuzzy", "crown")
        assert self.schedule[3].hats == ("slouch",)


class TestDrafts:
    """Ported from the save-schedule cases in port:src/app/admin/actions.test.ts."""

    draft = ScheduleDraft(
        rows=(
            DraftRow(start="2020-01-03T18:00", hats=("saucer",)),
            DraftRow(start="2020-01-03T14:00", hats=("wizard",)),
        ),
        end="2020-01-03T22:00",
    )

    def test_saves_shifts_in_time_order_each_ending_at_the_next_start(self) -> None:
        assert json.loads(draft_to_json(self.draft)) == [
            {
                "start": "2020-01-03T22:00:00.000Z",
                "end": "2020-01-04T02:00:00.000Z",
                "hats": ["wizard"],
            },
            {
                "start": "2020-01-04T02:00:00.000Z",
                "end": "2020-01-04T06:00:00.000Z",
                "hats": ["saucer"],
            },
        ]

    def test_rejects_a_row_without_a_start(self) -> None:
        bad = ScheduleDraft(rows=(DraftRow(start="", hats=("wizard",)),), end="2020-01-03T22:00")
        with pytest.raises(ScheduleParseError, match="shift 1 needs"):
            draft_to_json(bad)

    def test_rejects_a_missing_end(self) -> None:
        bad = ScheduleDraft(rows=(DraftRow(start="2020-01-03T14:00", hats=("wizard",)),), end="")
        with pytest.raises(ScheduleParseError, match="the last shift's end needs"):
            draft_to_json(bad)

    def test_rejects_two_rows_with_the_same_start(self) -> None:
        bad = ScheduleDraft(
            rows=(
                DraftRow(start="2020-01-03T14:00", hats=("wizard",)),
                DraftRow(start="2020-01-03T14:00", hats=("crown",)),
            ),
            end="2020-01-03T22:00",
        )
        with pytest.raises(ScheduleParseError, match="two shifts start"):
            draft_to_json(bad)

    def test_rejects_an_end_before_the_last_start(self) -> None:
        bad = ScheduleDraft(
            rows=(DraftRow(start="2020-01-03T14:00", hats=("wizard",)),),
            end="2020-01-03T13:00",
        )
        with pytest.raises(ScheduleParseError, match="end must be after start"):
            draft_to_json(bad)

    def test_rejects_an_unknown_hat(self) -> None:
        bad = ScheduleDraft(
            rows=(DraftRow(start="2020-01-03T14:00", hats=("fedora",)),),
            end="2020-01-03T22:00",
        )
        with pytest.raises(ScheduleParseError, match="unknown hat"):
            draft_to_json(bad)

    def test_accepts_a_hat_a_given_catalog_has(self) -> None:
        draft = ScheduleDraft(
            rows=(DraftRow(start="2020-01-03T14:00", hats=("sombrero",)),),
            end="2020-01-03T22:00",
        )
        with pytest.raises(ScheduleParseError, match="unknown hat"):
            draft_to_json(draft)
        assert json.loads(draft_to_json(draft, WITH_SOMBRERO))[0]["hats"] == ["sombrero"]

    def test_accepts_a_row_with_no_hats(self) -> None:
        null_shift = ScheduleDraft(
            rows=(DraftRow(start="2020-01-03T14:00", hats=()),), end="2020-01-03T22:00"
        )
        assert json.loads(draft_to_json(null_shift)) == [
            {
                "start": "2020-01-03T22:00:00.000Z",
                "end": "2020-01-04T06:00:00.000Z",
                "hats": [],
            }
        ]

    def test_clears_with_an_empty_draft(self) -> None:
        assert draft_to_json(ScheduleDraft(rows=(), end="")) == "[]"

    def test_draft_from_schedule_round_trips_through_draft_to_json(self) -> None:
        schedule = parsed(
            shift("10:00", "11:00", ["wizard"]),
            shift("11:00", "12:00", []),
            shift("12:00", "13:00", ["crown", "fuzzy"]),
        )
        draft = draft_from_schedule(schedule)
        assert draft.rows[0].start == "2020-01-01T10:00"
        assert draft.end == "2020-01-01T13:00"
        assert parse_schedule(draft_to_json(draft)) == schedule

    def test_add_shift_continues_from_the_last_end_with_the_same_length(self) -> None:
        grown = add_shift(self.draft)
        assert grown.rows[-1] == DraftRow(start="2020-01-03T22:00", hats=())
        # The length comes from the last row in draft order, which starts at
        # 14:00, so the draft's 22:00 end makes the new shift eight hours long.
        assert grown.end == "2020-01-04T06:00"

    def test_add_shift_appends_a_row_when_times_do_not_parse(self) -> None:
        unparseable = ScheduleDraft(
            rows=(DraftRow(start="soon", hats=("wizard",)),), end="2020-01-03T22:00"
        )
        grown = add_shift(unparseable)
        assert grown.rows[-1] == DraftRow(start="2020-01-03T22:00", hats=())
        assert grown.end == "2020-01-03T22:00"

        empty = add_shift(ScheduleDraft(rows=(), end=""))
        assert empty.rows == (DraftRow(start="", hats=()),)
        assert empty.end == ""
