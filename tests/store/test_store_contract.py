"""The HatStore contract, run against the fake, SQLite, GCS JSON and Postgres.

Ported from port:src/lib/store/file.test.ts, with the cases that the Python
interface changed rewritten as section 7.4 of the plan describes.
"""

import uuid
from datetime import UTC, datetime

import pytest

from hat_tricks.hats import HAT_IDS, HAT_NAME_MAX
from hat_tricks.photos.types import new_photo_id
from hat_tricks.score import Steal
from hat_tricks.store.types import NAME_MAX, DuplicateHat, HatStore, StoredSchedule
from tests.store.conftest import Backend

SOMBRERO = "Woven sombrero"

AT = datetime(2020, 1, 3, 22, 0, tzinfo=UTC)
EARLIER = datetime(2020, 1, 3, 21, 0, tzinfo=UTC)


def test_is_empty_when_the_database_is_new(store: HatStore) -> None:
    steals, names = store.load_steals()
    assert steals == []
    assert names == {}
    assert store.list_steal_log() == []
    assert store.list_people() == []
    assert store.load_schedule() == StoredSchedule(raw=None, version=0)
    assert [row.id for row in store.list_hats()] == list(HAT_IDS)
    assert store.list_bonuses() == []


def test_creates_the_file_and_its_directory_on_the_first_write(backend: Backend) -> None:
    if backend.name != "sqlite":
        pytest.skip("the database file path is specific to SQLite")
    assert backend.sqlite_path is not None
    assert not backend.sqlite_path.parent.exists()
    store = backend.make()
    assert store.save_schedule("[]", 0, "admin") is True
    assert backend.sqlite_path.exists()
    assert store.load_schedule() == StoredSchedule(raw="[]", version=1)


def test_records_lists_and_deletes_steals(store: HatStore) -> None:
    ada = store.find_or_create_person("Ada")
    grace = store.find_or_create_person("Grace")
    store.record_steal(Steal(hat_id="wizard", user_id=ada.id, stolen_at=AT), "admin")
    store.record_steal(Steal(hat_id="crown", user_id=grace.id, stolen_at=EARLIER), "admin")

    steals, names = store.load_steals()
    assert [steal.hat_id for steal in steals] == ["crown", "wizard"]
    assert steals[1] == Steal(hat_id="wizard", user_id=ada.id, stolen_at=AT)
    assert names[ada.id] == "Ada"
    assert names[grace.id] == "Grace"

    log = store.list_steal_log()
    assert [row.hat_id for row in log] == ["wizard", "crown"]
    assert log[0].thief == "Ada"
    assert log[0].recorded_by == "admin"
    assert log[0].person_id == ada.id

    store.delete_steal(log[0].id)
    assert [row.id for row in store.list_steal_log()] == [log[1].id]


def test_saves_the_schedule_with_a_version_check(store: HatStore) -> None:
    assert store.save_schedule("[]", 0, "admin") is True
    assert store.load_schedule() == StoredSchedule(raw="[]", version=1)
    assert store.save_schedule("[1]", 0, "admin") is False
    assert store.load_schedule() == StoredSchedule(raw="[]", version=1)
    assert store.save_schedule("[1]", 1, "admin") is True
    assert store.load_schedule().version == 2


def test_uses_the_override_schedule_and_refuses_to_replace_it(backend: Backend) -> None:
    store = backend.make(schedule_override="[]")
    assert store.load_schedule() == StoredSchedule(raw="[]", version=0)
    assert store.save_schedule("[1]", 0, "admin") is False
    assert store.load_schedule() == StoredSchedule(raw="[]", version=0)


def test_refuses_a_first_save_with_a_nonzero_expected_version(store: HatStore) -> None:
    assert store.save_schedule("[]", 1, "admin") is False
    assert store.load_schedule() == StoredSchedule(raw=None, version=0)


def test_records_the_photo_id(store: HatStore) -> None:
    thief = store.find_or_create_person("Ada")
    photo_id = new_photo_id()
    store.record_steal(
        Steal(hat_id="wizard", user_id=thief.id, stolen_at=AT), "Ada", photo_id=photo_id
    )
    store.record_steal(Steal(hat_id="crown", user_id=thief.id, stolen_at=EARLIER), "admin")
    log = store.list_steal_log()
    assert [(row.hat_id, row.photo_id) for row in log] == [
        ("wizard", photo_id),
        ("crown", None),
    ]


def test_delete_returns_the_deleted_row(store: HatStore) -> None:
    thief = store.find_or_create_person("Ada")
    steal_id = store.record_steal(Steal(hat_id="wizard", user_id=thief.id, stolen_at=AT), "admin")
    deleted = store.delete_steal(steal_id)
    assert deleted is not None
    assert deleted.id == steal_id
    assert deleted.hat_id == "wizard"
    assert deleted.thief == "Ada"
    assert store.list_steal_log() == []


def test_delete_of_a_missing_id_returns_none(store: HatStore) -> None:
    assert store.delete_steal(str(uuid.uuid4())) is None


def test_finds_an_existing_person_by_name_key(store: HatStore) -> None:
    first = store.find_or_create_person("Ada Lovelace")
    again = store.find_or_create_person("  ada   LOVELACE ")
    assert again.id == first.id
    assert [person.id for person in store.list_people()] == [first.id]


def test_keeps_the_first_spelling_as_the_display_name(store: HatStore) -> None:
    store.find_or_create_person("  Ada   Lovelace ")
    person = store.find_or_create_person("ADA LOVELACE")
    assert person.name == "Ada Lovelace"


def test_refuses_blank_and_overlong_names(store: HatStore) -> None:
    for name in ("", "   ", "\t\n", "x" * (NAME_MAX + 1)):
        with pytest.raises(ValueError):
            store.find_or_create_person(name)
    assert store.find_or_create_person("x" * NAME_MAX).name == "x" * NAME_MAX


def test_lists_people_sorted_by_name(store: HatStore) -> None:
    for name in ("zoe", "Ada", "bob"):
        store.find_or_create_person(name)
    assert [person.name for person in store.list_people()] == ["Ada", "bob", "zoe"]


def test_returns_aware_utc_datetimes(store: HatStore) -> None:
    thief = store.find_or_create_person("Ada")
    store.record_steal(Steal(hat_id="wizard", user_id=thief.id, stolen_at=AT), "admin")
    row = store.list_steal_log()[0]
    assert row.stolen_at.tzinfo is not None
    assert row.stolen_at.utcoffset().total_seconds() == 0
    assert row.stolen_at == AT
    steal = store.load_steals().steals[0]
    assert steal.stolen_at.tzinfo is not None
    assert steal.stolen_at == AT


def test_orders_equal_stolen_at_by_creation(store: HatStore) -> None:
    thief = store.find_or_create_person("Ada")
    store.record_steal(Steal(hat_id="wizard", user_id=thief.id, stolen_at=AT), "admin")
    store.record_steal(Steal(hat_id="crown", user_id=thief.id, stolen_at=AT), "admin")
    assert [steal.hat_id for steal in store.load_steals().steals] == ["wizard", "crown"]
    assert [row.hat_id for row in store.list_steal_log()] == ["crown", "wizard"]


def test_starts_with_the_six_builtin_hats(store: HatStore) -> None:
    rows = store.list_hats()
    assert [row.id for row in rows] == list(HAT_IDS)
    assert rows[0].name == "Wizard hat"
    for row in rows:
        assert row.photo_id is None
        assert row.added_by is None
        assert row.added_at is None


def test_adds_a_hat_after_the_builtin_ones(store: HatStore) -> None:
    photo_id = new_photo_id()
    added = store.add_hat(SOMBRERO, photo_id, added_by="Ada")
    assert added.id == "woven-sombrero"
    assert added.name == SOMBRERO
    assert added.photo_id == photo_id
    assert added.added_by == "Ada"
    assert added.added_at is not None
    assert added.added_at.tzinfo is not None
    assert added.added_at.utcoffset().total_seconds() == 0

    rows = store.list_hats()
    assert [row.id for row in rows] == [*HAT_IDS, "woven-sombrero"]
    assert rows[-1] == added


def test_adds_a_hat_nobody_is_credited_for(store: HatStore) -> None:
    added = store.add_hat(SOMBRERO, new_photo_id())
    assert added.added_by is None
    assert store.list_hats()[-1].added_by is None


def test_lists_added_hats_oldest_first(store: HatStore) -> None:
    first = store.add_hat(SOMBRERO, new_photo_id())
    second = store.add_hat("Felt fedora", new_photo_id())
    assert [row.id for row in store.list_hats()[-2:]] == [first.id, second.id]


def test_refuses_a_name_whose_id_a_hat_already_has(store: HatStore) -> None:
    store.add_hat(SOMBRERO, new_photo_id())
    for name in (SOMBRERO, "  woven   SOMBRERO ", "Woven, sombrero!"):
        with pytest.raises(DuplicateHat):
            store.add_hat(name, new_photo_id())
    with pytest.raises(DuplicateHat):
        store.add_hat("Crown", new_photo_id())
    # A built-in hat's name, whose id would be free: two hats with one name
    # would give the pages two boards with the same heading.
    with pytest.raises(DuplicateHat):
        store.add_hat("spiked CROWN", new_photo_id())
    assert len(store.list_hats()) == len(HAT_IDS) + 1


def test_refuses_a_hat_name_with_no_id_in_it(store: HatStore) -> None:
    for name in ("", "   ", "!!!", "x" * (HAT_NAME_MAX + 1)):
        with pytest.raises(ValueError):
            store.add_hat(name, new_photo_id())
    assert len(store.list_hats()) == len(HAT_IDS)


def test_records_a_steal_of_an_added_hat(store: HatStore) -> None:
    hat = store.add_hat(SOMBRERO, new_photo_id())
    thief = store.find_or_create_person("Ada")
    store.record_steal(Steal(hat_id=hat.id, user_id=thief.id, stolen_at=AT), "admin")
    assert [row.hat_id for row in store.list_steal_log()] == [hat.id]
    assert [steal.hat_id for steal in store.load_steals().steals] == [hat.id]


def test_records_lists_and_deletes_a_bonus(store: HatStore) -> None:
    ada = store.find_or_create_person("Ada")
    bonus_id = store.record_bonus(
        person_id=ada.id,
        points=5,
        reason="Added the Woven sombrero",
        awarded_at=AT,
        recorded_by="admin",
    )

    (row,) = store.list_bonuses()
    assert row.id == bonus_id
    assert row.person_id == ada.id
    assert row.person == "Ada"
    assert row.points == 5
    assert row.reason == "Added the Woven sombrero"
    assert row.awarded_at == AT
    assert row.awarded_at.utcoffset().total_seconds() == 0
    assert row.recorded_by == "admin"

    assert store.delete_bonus(bonus_id) == row
    assert store.list_bonuses() == []
    assert store.delete_bonus(bonus_id) is None


def test_lists_bonuses_newest_first(store: HatStore) -> None:
    ada = store.find_or_create_person("Ada")
    older = store.record_bonus(
        person_id=ada.id, points=5, reason="first", awarded_at=EARLIER, recorded_by="admin"
    )
    newer = store.record_bonus(
        person_id=ada.id, points=5, reason="second", awarded_at=AT, recorded_by="admin"
    )
    assert [row.id for row in store.list_bonuses()] == [newer, older]


def test_refuses_a_bonus_with_a_naive_awarded_at(store: HatStore) -> None:
    ada = store.find_or_create_person("Ada")
    with pytest.raises(ValueError):
        store.record_bonus(
            person_id=ada.id,
            points=5,
            reason="Added a hat",
            awarded_at=AT.replace(tzinfo=None),
            recorded_by="admin",
        )
    assert store.list_bonuses() == []


def test_refuses_a_bonus_for_someone_who_is_not_in_the_store(store: HatStore) -> None:
    with pytest.raises(ValueError):
        store.record_bonus(
            person_id="11111111-1111-4111-8111-111111111111",
            points=5,
            reason="Added a hat",
            awarded_at=AT,
            recorded_by="admin",
        )
    assert store.list_bonuses() == []
