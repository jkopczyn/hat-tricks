"""Tests for the in-memory fakes that every track's tests use."""

from datetime import UTC, datetime

import pytest

from hat_tricks.photos.types import is_photo_id, new_photo_id
from hat_tricks.score import Steal
from hat_tricks.store.types import NAME_MAX, Person, StoredSchedule
from tests.fakes import MemoryHatStore, MemoryPhotoStore

AT = datetime(2020, 1, 1, 18, 0, tzinfo=UTC)
LATER = datetime(2020, 1, 1, 19, 0, tzinfo=UTC)


def test_memory_store_records_lists_and_deletes() -> None:
    store = MemoryHatStore()
    ada = store.find_or_create_person("Ada")
    grace = store.find_or_create_person("Grace")
    first = store.record_steal(Steal("wizard", ada.id, AT), "admin")
    second = store.record_steal(Steal("crown", grace.id, LATER), "Ada", photo_id=new_photo_id())

    log = store.list_steal_log()
    assert [row.id for row in log] == [second, first]
    assert log[0].thief == "Grace"
    assert log[0].recorded_by == "Ada"
    assert log[1].photo_id is None

    loaded = store.load_steals()
    assert [(steal.hat_id, steal.user_id) for steal in loaded.steals] == [
        ("wizard", ada.id),
        ("crown", grace.id),
    ]
    assert loaded.names == {ada.id: "Ada", grace.id: "Grace"}
    assert [person.name for person in store.list_people()] == ["Ada", "Grace"]

    deleted = store.delete_steal(first)
    assert deleted is not None
    assert deleted.id == first
    assert [row.id for row in store.list_steal_log()] == [second]
    assert store.delete_steal(first) is None


def test_memory_store_finds_or_creates_by_name_key() -> None:
    store = MemoryHatStore()
    first = store.find_or_create_person("Ada Lovelace")
    again = store.find_or_create_person("  ada   LOVELACE ")
    assert again.id == first.id
    assert again.name == "Ada Lovelace"
    assert len(store.list_people()) == 1

    with pytest.raises(ValueError):
        store.find_or_create_person("   ")
    with pytest.raises(ValueError):
        store.find_or_create_person("A" * (NAME_MAX + 1))


def test_memory_store_failure_switches_raise() -> None:
    store = MemoryHatStore(people=[Person(id="p1", name="Ada")])

    store.fail_load_schedule = True
    with pytest.raises(RuntimeError, match="network"):
        store.load_schedule()
    store.fail_load_schedule = False
    assert store.load_schedule().version == 0

    store.fail_find_or_create = True
    with pytest.raises(RuntimeError, match="store down"):
        store.find_or_create_person("Grace")
    store.fail_find_or_create = False

    store.fail_record_steal = True
    with pytest.raises(RuntimeError, match="store down"):
        store.record_steal(Steal("wizard", "p1", AT), "admin")
    assert store.list_steal_log() == []


def test_memory_store_checks_the_schedule_version() -> None:
    store = MemoryHatStore()
    assert store.load_schedule().raw is None
    assert store.save_schedule("[]", 1, "admin") is False
    assert store.save_schedule("[]", 0, "admin") is True
    stored = store.load_schedule()
    assert stored.raw == "[]"
    assert stored.version == 1
    assert store.save_schedule('[{"a":1}]', 0, "admin") is False
    assert store.load_schedule().raw == "[]"

    override = MemoryHatStore(schedule_override="[]")
    assert override.load_schedule() == StoredSchedule(raw="[]", version=0)
    assert override.save_schedule("[]", 0, "admin") is False


def test_memory_photo_store_round_trips() -> None:
    photos = MemoryPhotoStore()
    photo_id = photos.put(b"jpeg-bytes")
    assert is_photo_id(photo_id)
    assert photos.get(photo_id) == b"jpeg-bytes"
    assert photos.photos == {photo_id: b"jpeg-bytes"}
    photos.delete(photo_id)
    assert photos.get(photo_id) is None
    photos.delete(photo_id)
    with pytest.raises(ValueError):
        photos.get("not-an-id")


def test_photo_ids_are_32_hex_characters() -> None:
    photo_id = new_photo_id()
    assert len(photo_id) == 32
    assert is_photo_id(photo_id)
    assert is_photo_id("0123456789abcdef0123456789abcdef")
    assert not is_photo_id("0123456789ABCDEF0123456789abcdef")
    assert not is_photo_id("0123456789abcdef0123456789abcde")
    assert not is_photo_id("0123456789abcdef0123456789abcdef0")
    assert not is_photo_id("")
