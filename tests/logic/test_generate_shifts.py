"""The shift-pattern generator: boundaries, balance, null shifts and refusals."""

import time
from datetime import datetime, timedelta

import pytest

from hat_tricks.hats import HAT_IDS
from hat_tricks.schedule import MAX_GENERATED_SHIFTS, ShiftPlanError, generate_shifts

SEEDS = range(60)


def pacific(iso: str) -> datetime:
    return datetime.fromisoformat(f"{iso}-08:00")


START = pacific("2020-01-01T12:00")


def generated(
    *,
    hours: float = 6,
    shift_minutes: int = 60,
    hats_per_shift: int = 2,
    null_shifts: int = 0,
    seed: int = 0,
    hats: tuple[str, ...] = HAT_IDS,
):
    return generate_shifts(
        start=START,
        end=START + timedelta(hours=hours),
        shift_minutes=shift_minutes,
        hats_per_shift=hats_per_shift,
        null_shifts=null_shifts,
        seed=seed,
        hats=hats,
    )


def counts(schedule) -> dict[str, int]:
    tally = dict.fromkeys(HAT_IDS, 0)
    for shift in schedule:
        for hat in shift.hats:
            tally[hat] += 1
    return tally


class TestShiftBoundaries:
    def test_covers_the_window_exactly_with_contiguous_shifts(self):
        schedule = generated(hours=6, shift_minutes=60)
        assert len(schedule) == 6
        assert schedule[0].start == START
        assert schedule[-1].end == START + timedelta(hours=6)
        for earlier, later in zip(schedule, schedule[1:], strict=False):
            assert earlier.end == later.start

    def test_gives_every_shift_the_requested_length(self):
        schedule = generated(hours=5, shift_minutes=90)
        lengths = [shift.end - shift.start for shift in schedule]
        assert lengths[:-1] == [timedelta(minutes=90)] * 3

    def test_makes_the_last_shift_shorter_when_the_window_does_not_divide(self):
        schedule = generated(hours=5, shift_minutes=90)
        assert len(schedule) == 4
        assert schedule[-1].end - schedule[-1].start == timedelta(minutes=30)
        assert schedule[-1].end == START + timedelta(hours=5)

    def test_makes_one_shift_when_the_window_is_exactly_one_shift_long(self):
        schedule = generated(hours=1, shift_minutes=60, hats_per_shift=1)
        assert len(schedule) == 1
        assert schedule[0].start == START
        assert schedule[0].end == START + timedelta(hours=1)


class TestBalance:
    @pytest.mark.parametrize("seed", SEEDS)
    @pytest.mark.parametrize("hats_per_shift", [1, 2, 3])
    def test_every_hat_appears_within_one_of_every_other(self, seed, hats_per_shift):
        tally = counts(generated(hours=10, hats_per_shift=hats_per_shift, seed=seed))
        assert max(tally.values()) - min(tally.values()) <= 1

    @pytest.mark.parametrize("seed", SEEDS)
    @pytest.mark.parametrize("hats_per_shift", [1, 2, 3])
    def test_no_hat_is_on_two_consecutive_shifts(self, seed, hats_per_shift):
        schedule = generated(hours=10, hats_per_shift=hats_per_shift, seed=seed)
        for earlier, later in zip(schedule, schedule[1:], strict=False):
            assert not set(earlier.hats) & set(later.hats)

    @pytest.mark.parametrize("seed", SEEDS)
    def test_no_hat_is_on_two_consecutive_shifts_across_a_null_shift(self, seed):
        schedule = generated(hours=10, hats_per_shift=3, null_shifts=3, seed=seed)
        for earlier, later in zip(schedule, schedule[1:], strict=False):
            assert not set(earlier.hats) & set(later.hats)

    @pytest.mark.parametrize("seed", SEEDS)
    def test_stays_balanced_when_the_counts_force_consecutive_shifts(self, seed):
        # Four hats of six on every shift leaves two to choose from, so some
        # hat has to repeat. The counts still have to come out even.
        schedule = generated(hours=10, hats_per_shift=4, seed=seed)
        tally = counts(schedule)
        assert max(tally.values()) - min(tally.values()) <= 1
        assert all(len(set(shift.hats)) == 4 for shift in schedule)

    @pytest.mark.parametrize("seed", SEEDS)
    @pytest.mark.parametrize("shifts", [2, 3, 7, 13])
    def test_stays_balanced_with_one_hat_short_of_all_of_them(self, seed, shifts):
        # Five hats of six leaves one off each shift, which is the tightest
        # case the counts still have to come out even for.
        schedule = generated(hours=shifts, hats_per_shift=len(HAT_IDS) - 1, seed=seed)
        tally = counts(schedule)
        assert sum(tally.values()) == shifts * (len(HAT_IDS) - 1)
        assert max(tally.values()) - min(tally.values()) <= 1

    @pytest.mark.parametrize("seed", SEEDS)
    def test_puts_every_hat_on_every_shift_when_asked_for_all_of_them(self, seed):
        schedule = generated(hours=4, hats_per_shift=len(HAT_IDS), seed=seed)
        assert all(set(shift.hats) == set(HAT_IDS) for shift in schedule)

    @pytest.mark.parametrize("seed", SEEDS)
    def test_gives_no_hats_at_all_when_hats_per_shift_is_zero(self, seed):
        schedule = generated(hours=4, hats_per_shift=0, seed=seed)
        assert len(schedule) == 4
        assert all(shift.hats == () for shift in schedule)

    def test_uses_only_the_hats_it_is_given(self):
        schedule = generated(hours=6, hats_per_shift=1, hats=("wizard", "crown"))
        assert {hat for shift in schedule for hat in shift.hats} == {"wizard", "crown"}

    def test_is_random_rather_than_the_same_pattern_every_time(self):
        patterns = {tuple(shift.hats for shift in generated(hours=10, seed=seed)) for seed in SEEDS}
        assert len(patterns) > 1

    def test_gives_the_same_schedule_for_the_same_seed(self):
        assert generated(hours=10, seed=7) == generated(hours=10, seed=7)


class TestNullShifts:
    @pytest.mark.parametrize("seed", SEEDS)
    def test_includes_exactly_the_number_of_null_shifts_asked_for(self, seed):
        schedule = generated(hours=10, null_shifts=3, seed=seed)
        assert len(schedule) == 10
        assert sum(1 for shift in schedule if not shift.hats) == 3

    @pytest.mark.parametrize("seed", SEEDS)
    def test_never_puts_a_null_shift_first(self, seed):
        schedule = generated(hours=10, null_shifts=4, seed=seed)
        assert schedule[0].hats != ()

    def test_puts_null_shifts_in_different_places_for_different_seeds(self):
        def nulls(seed: int) -> tuple[int, ...]:
            schedule = generated(hours=10, null_shifts=2, seed=seed)
            return tuple(index for index, shift in enumerate(schedule) if not shift.hats)

        assert len({nulls(seed) for seed in SEEDS}) > 1

    @pytest.mark.parametrize("seed", SEEDS)
    def test_keeps_the_hats_balanced_over_the_shifts_that_have_hats(self, seed):
        tally = counts(generated(hours=10, null_shifts=3, seed=seed))
        assert sum(tally.values()) == 7 * 2
        assert max(tally.values()) - min(tally.values()) <= 1

    def test_fills_the_whole_window_with_the_last_shift_null(self):
        # A null shift can be last; only the first position is reserved.
        schedules = [generated(hours=4, null_shifts=3, seed=seed) for seed in SEEDS]
        assert any(schedule[-1].hats == () for schedule in schedules)
        assert all(schedule[-1].end == START + timedelta(hours=4) for schedule in schedules)


class TestRefusals:
    def test_refuses_more_hats_per_shift_than_there_are_hats(self):
        with pytest.raises(ShiftPlanError):
            generated(hats_per_shift=len(HAT_IDS) + 1)

    def test_refuses_a_negative_number_of_hats_per_shift(self):
        with pytest.raises(ShiftPlanError):
            generated(hats_per_shift=-1)

    def test_refuses_a_window_shorter_than_one_shift(self):
        with pytest.raises(ShiftPlanError):
            generated(hours=1, shift_minutes=90)

    def test_refuses_a_window_that_ends_before_it_starts(self):
        with pytest.raises(ShiftPlanError):
            generate_shifts(
                start=START,
                end=START - timedelta(hours=1),
                shift_minutes=60,
                hats_per_shift=1,
                null_shifts=0,
                seed=0,
            )

    def test_refuses_an_empty_window(self):
        with pytest.raises(ShiftPlanError):
            generated(hours=0)

    def test_refuses_a_shift_length_of_zero_minutes(self):
        with pytest.raises(ShiftPlanError):
            generated(shift_minutes=0)

    def test_refuses_more_null_shifts_than_there_is_room_for(self):
        with pytest.raises(ShiftPlanError):
            generated(hours=4, null_shifts=4)

    def test_refuses_a_negative_number_of_null_shifts(self):
        with pytest.raises(ShiftPlanError):
            generated(null_shifts=-1)

    def test_refuses_no_hats_to_choose_from(self):
        with pytest.raises(ShiftPlanError):
            generated(hats=(), hats_per_shift=0)

    def test_refuses_more_shifts_than_the_editor_can_hold(self):
        with pytest.raises(ShiftPlanError):
            generated(hours=MAX_GENERATED_SHIFTS + 1, shift_minutes=60)

    def test_allows_exactly_the_largest_number_of_shifts(self):
        schedule = generated(hours=MAX_GENERATED_SHIFTS, shift_minutes=60)
        assert len(schedule) == MAX_GENERATED_SHIFTS


class TestOversizedNumbers:
    def test_refuses_a_shift_length_too_large_for_a_timedelta(self):
        with pytest.raises(ShiftPlanError):
            generated(shift_minutes=10**18)

    def test_refuses_a_very_long_window_without_walking_every_shift(self):
        # The refusal has to come from the shift count, not from building the
        # list of boundaries first, so a window of a thousand years with
        # one-minute shifts is refused straight away.
        started = time.monotonic()
        with pytest.raises(ShiftPlanError):
            generated(hours=1000 * 365 * 24, shift_minutes=1)
        assert time.monotonic() - started < 2
