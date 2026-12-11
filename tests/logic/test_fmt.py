"""Ported from the format blocks of port:src/lib/view.test.ts."""

import re
from datetime import datetime, timedelta

import pytest

from hat_tricks.fmt import format_clock_time, format_hold_length, format_shift_time

# U+00A0 and U+202F: the two spaces ICU puts before AM/PM.
ODD_SPACES = re.compile("[  ]")


def pacific(iso: str) -> datetime:
    return datetime.fromisoformat(f"{iso}-08:00")


class TestFormatShiftTime:
    def test_formats_a_pacific_instant_as_a_short_weekday_and_time(self) -> None:
        assert format_shift_time("2020-01-04T15:45:00-08:00") == "Sat 3:45 PM"

    def test_accepts_a_date_as_well_as_a_string(self) -> None:
        assert format_shift_time(pacific("2020-01-04T15:45:00")) == "Sat 3:45 PM"

    def test_uses_plain_spaces_only(self) -> None:
        label = format_shift_time("2020-01-04T15:45:00-08:00")
        assert ODD_SPACES.search(label) is None
        assert "," not in label


class TestFormatClockTime:
    def test_adds_seconds(self) -> None:
        assert format_clock_time("2020-01-04T15:45:07-08:00") == "Sat 3:45:07 PM"

    def test_uses_plain_spaces_only(self) -> None:
        assert ODD_SPACES.search(format_clock_time("2020-01-04T15:45:07-08:00")) is None


def test_formats_midnight_and_noon() -> None:
    assert format_shift_time("2020-01-04T00:00:00-08:00") == "Sat 12:00 AM"
    assert format_shift_time("2020-01-04T12:00:00-08:00") == "Sat 12:00 PM"
    assert format_clock_time("2020-01-04T00:00:09-08:00") == "Sat 12:00:09 AM"


def test_formats_summer_times_in_pdt() -> None:
    # 2020-07-04 15:45 PDT is 22:45 UTC; the label must read back as Pacific.
    assert format_shift_time("2020-07-04T22:45:00Z") == "Sat 3:45 PM"
    assert format_clock_time("2020-07-04T22:45:07Z") == "Sat 3:45:07 PM"


def test_rejects_an_unparseable_string() -> None:
    with pytest.raises(ValueError):
        format_shift_time("not a time")
    with pytest.raises(ValueError):
        format_clock_time("whenever")


class TestFormatHoldLength:
    def test_writes_hours_and_minutes(self) -> None:
        assert format_hold_length(timedelta(hours=2, minutes=5)) == "2h 05m"

    def test_writes_minutes_alone_under_an_hour(self) -> None:
        assert format_hold_length(timedelta(minutes=45)) == "45m"
        assert format_hold_length(timedelta(minutes=0, seconds=59)) == "0m"

    def test_drops_the_seconds(self) -> None:
        assert format_hold_length(timedelta(hours=1, minutes=1, seconds=59)) == "1h 01m"

    def test_keeps_counting_hours_past_a_day(self) -> None:
        assert format_hold_length(timedelta(days=1, hours=3, minutes=7)) == "27h 07m"

    def test_reads_a_negative_length_as_nothing(self) -> None:
        assert format_hold_length(timedelta(minutes=-5)) == "0m"
