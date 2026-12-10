"""Tests for hat_tricks.timeutil. The TypeScript app had no tests for time.ts."""

from datetime import UTC, datetime, timedelta, timezone

import pytest

from hat_tricks.timeutil import (
    from_pacific_wall,
    parse_iso_instant,
    to_iso,
    to_pacific_wall,
)


def test_to_iso_writes_utc_with_milliseconds() -> None:
    at = datetime(2020, 1, 1, 10, 0, tzinfo=timezone(timedelta(hours=-8)))
    assert to_iso(at) == "2020-01-01T18:00:00.000Z"


def test_to_iso_truncates_microseconds() -> None:
    at = datetime(2020, 1, 1, 18, 0, 0, 123999, tzinfo=UTC)
    assert to_iso(at) == "2020-01-01T18:00:00.123Z"


def test_to_iso_refuses_a_naive_datetime() -> None:
    with pytest.raises(ValueError):
        to_iso(datetime(2020, 1, 1, 18, 0))


def test_to_pacific_wall_in_winter() -> None:
    assert to_pacific_wall(datetime(2020, 1, 3, 22, 0, tzinfo=UTC)) == "2020-01-03T14:00"


def test_to_pacific_wall_in_summer() -> None:
    assert to_pacific_wall(datetime(2020, 7, 3, 21, 0, tzinfo=UTC)) == "2020-07-03T14:00"


def test_from_pacific_wall_round_trips() -> None:
    for at in (
        datetime(2020, 1, 3, 22, 0, tzinfo=UTC),
        datetime(2020, 7, 3, 21, 0, tzinfo=UTC),
    ):
        assert from_pacific_wall(to_pacific_wall(at)) == at


def test_from_pacific_wall_allows_surrounding_whitespace() -> None:
    assert from_pacific_wall("  2020-01-03T14:00 \n") == datetime(2020, 1, 3, 22, 0, tzinfo=UTC)


def test_from_pacific_wall_rejects_malformed_and_impossible_values() -> None:
    for value in ("soon", "", "2020-02-30T10:00", "2020-01-01T10:00:00"):
        assert from_pacific_wall(value) is None


def test_from_pacific_wall_uses_the_first_of_two_ambiguous_times() -> None:
    assert from_pacific_wall("2020-11-01T01:30") == datetime(2020, 11, 1, 8, 30, tzinfo=UTC)


def test_from_pacific_wall_in_the_spring_gap() -> None:
    assert from_pacific_wall("2020-03-08T02:30") == datetime(2020, 3, 8, 10, 30, tzinfo=UTC)


def test_parse_iso_instant_accepts_z_and_offsets() -> None:
    expected = datetime(2020, 1, 1, 18, 0, tzinfo=UTC)
    assert parse_iso_instant("2020-01-01T18:00:00Z") == expected
    assert parse_iso_instant("2020-01-01T18:00:00.000Z") == expected
    assert parse_iso_instant("2020-01-01T10:00:00-08:00") == expected


def test_parse_iso_instant_treats_a_missing_offset_as_utc() -> None:
    assert parse_iso_instant("2020-01-01T18:00:00") == datetime(2020, 1, 1, 18, 0, tzinfo=UTC)


def test_parse_iso_instant_returns_none_for_junk() -> None:
    for value in ("not a time", "whenever", None, 42):
        assert parse_iso_instant(value) is None
