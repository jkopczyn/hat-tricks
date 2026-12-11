"""The HatStore contract, run against the fake, SQLite, GCS JSON and Postgres.

Ported from port:src/lib/store/file.test.ts, with the cases that the Python
interface changed rewritten as section 7.4 of the plan describes.
"""

import uuid
from datetime import UTC, datetime

import pytest

from hat_tricks.photos.types import new_photo_id
from hat_tricks.score import Steal
from hat_tricks.store.types import NAME_MAX, HatStore, StoredSchedule
from tests.store.conftest import Backend

AT = datetime(2020, 1, 3, 22, 0, tzinfo=UTC)
EARLIER = datetime(2020, 1, 3, 21, 0, tzinfo=UTC)


def test_is_empty_when_the_database_is_new(store: HatStore) -> None:
    steals, names = store.load_steals()
    assert steals == []
    assert names == {}
    assert store.list_steal_log() == []
    assert store.list_people() == []
    assert store.load_schedule() == StoredSchedule(raw=None, version=0)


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


def test_merges_one_player_into_another(store: HatStore) -> None:
    away = store.find_or_create_person("Adaa")
    keep = store.find_or_create_person("Ada")
    store.record_steal(Steal(hat_id="wizard", user_id=away.id, stolen_at=EARLIER), "admin")
    store.record_steal(Steal(hat_id="crown", user_id=keep.id, stolen_at=AT), "admin")

    store.merge_people(away.id, keep.id)

    steals, names = store.load_steals()
    assert [steal.user_id for steal in steals] == [keep.id, keep.id]
    assert away.id not in names
    assert names == {keep.id: "Ada"}
    assert [(person.id, person.name) for person in store.list_people()] == [(keep.id, "Ada")]
    log = store.list_steal_log()
    assert {row.person_id for row in log} == {keep.id}
    assert {row.thief for row in log} == {"Ada"}


def test_merges_a_player_who_has_no_steals(store: HatStore) -> None:
    away = store.find_or_create_person("Adaa")
    keep = store.find_or_create_person("Ada")
    store.record_steal(Steal(hat_id="wizard", user_id=keep.id, stolen_at=AT), "admin")

    store.merge_people(away.id, keep.id)

    assert [person.id for person in store.list_people()] == [keep.id]
    assert [row.person_id for row in store.list_steal_log()] == [keep.id]


def test_a_merged_away_spelling_can_be_used_again(store: HatStore) -> None:
    away = store.find_or_create_person("Adaa")
    keep = store.find_or_create_person("Ada")
    store.merge_people(away.id, keep.id)

    again = store.find_or_create_person("Adaa")

    assert again.id != away.id
    assert {person.name for person in store.list_people()} == {"Ada", "Adaa"}


def test_merging_a_player_into_itself_is_refused(store: HatStore) -> None:
    person = store.find_or_create_person("Ada")
    store.record_steal(Steal(hat_id="wizard", user_id=person.id, stolen_at=AT), "admin")

    with pytest.raises(ValueError):
        store.merge_people(person.id, person.id)

    assert [found.id for found in store.list_people()] == [person.id]
    assert len(store.list_steal_log()) == 1


def test_merging_an_unknown_id_raises(store: HatStore) -> None:
    person = store.find_or_create_person("Ada")
    store.record_steal(Steal(hat_id="wizard", user_id=person.id, stolen_at=AT), "admin")
    missing = str(uuid.uuid4())

    for from_id, into_id in ((missing, person.id), (person.id, missing)):
        with pytest.raises(ValueError):
            store.merge_people(from_id, into_id)

    assert [found.id for found in store.list_people()] == [person.id]
    assert [row.person_id for row in store.list_steal_log()] == [person.id]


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
