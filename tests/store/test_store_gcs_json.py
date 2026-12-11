"""The GCS JSON store's own behavior, beyond the shared contract.

The contract suite in test_store_contract.py already runs against this store
through the gcs_json backend in conftest.py. These tests cover the object
layout, the optimistic concurrency retries, and the factory.
"""

import json
from datetime import UTC, datetime, timedelta, timezone

import pytest
from google.api_core.exceptions import PreconditionFailed

from hat_tricks.score import Steal
from hat_tricks.store import open_store
from hat_tricks.store.gcs_json import DEFAULT_OBJECT, MAX_RETRIES, GcsJsonHatStore
from hat_tricks.store.sql import SqlHatStore
from hat_tricks.store.types import ConcurrentWrite
from tests.fakes import FakeGcsBlob, FakeGcsClient

BUCKET = "hat-data"
AT = datetime(2020, 1, 3, 22, 0, tzinfo=UTC)


def make_store(
    client: FakeGcsClient, sleeps: list[float] | None = None, **kwargs
) -> GcsJsonHatStore:
    record = sleeps.append if sleeps is not None else (lambda _seconds: None)
    return GcsJsonHatStore(BUCKET, client=client, sleep=record, **kwargs)


def stored_json(client: FakeGcsClient, name: str = DEFAULT_OBJECT) -> dict:
    return json.loads(client.objects[(BUCKET, name)].data)


def test_keeps_everything_in_one_json_object() -> None:
    client = FakeGcsClient()
    store = make_store(client)
    ada = store.find_or_create_person("Ada")
    pacific = timezone(timedelta(hours=-8))
    store.record_steal(
        Steal(hat_id="wizard", user_id=ada.id, stolen_at=AT.astimezone(pacific)), "admin"
    )
    assert store.save_schedule("[]", 0, "admin") is True

    assert list(client.objects) == [(BUCKET, "hat-tricks.json")]
    assert client.objects[(BUCKET, DEFAULT_OBJECT)].content_type == "application/json"
    data = stored_json(client)
    assert [person["name"] for person in data["people"]] == ["Ada"]
    steal = data["steals"][0]
    assert steal["hat_id"] == "wizard"
    assert datetime.fromisoformat(steal["stolen_at"]) == AT
    assert datetime.fromisoformat(steal["stolen_at"]).tzinfo is not None
    assert datetime.fromisoformat(steal["created_at"]).tzinfo is not None
    assert data["schedule"]["shifts"] == "[]"
    assert data["schedule"]["version"] == 1
    assert data["schedule"]["updated_by"] == "admin"


def test_uses_the_object_name_it_is_given() -> None:
    client = FakeGcsClient()
    store = make_store(client, object_name="other/data.json")
    store.find_or_create_person("Ada")
    assert list(client.objects) == [(BUCKET, "other/data.json")]
    assert [
        person.name for person in make_store(client, object_name="other/data.json").list_people()
    ] == ["Ada"]
    assert make_store(client).list_people() == []


def test_names_only_people_with_steals() -> None:
    store = make_store(FakeGcsClient())
    ada = store.find_or_create_person("Ada")
    store.find_or_create_person("Grace")
    store.record_steal(Steal(hat_id="wizard", user_id=ada.id, stolen_at=AT), "admin")
    assert store.load_steals().names == {ada.id: "Ada"}


def test_orders_equal_stolen_at_by_creation_across_instances() -> None:
    client = FakeGcsClient()
    first = make_store(client)
    second = make_store(client)
    ada = first.find_or_create_person("Ada")
    first.record_steal(Steal(hat_id="wizard", user_id=ada.id, stolen_at=AT), "admin")
    second.record_steal(Steal(hat_id="crown", user_id=ada.id, stolen_at=AT), "admin")
    first.record_steal(Steal(hat_id="saucer", user_id=ada.id, stolen_at=AT), "admin")
    assert [steal.hat_id for steal in second.load_steals().steals] == ["wizard", "crown", "saucer"]


def test_writes_nothing_when_nothing_changes() -> None:
    client = FakeGcsClient()
    store = make_store(client)
    store.find_or_create_person("Ada")
    uploads = client.uploads
    store.find_or_create_person(" ada ")
    assert store.save_schedule("[]", 3, "admin") is False
    assert store.delete_steal("00000000-0000-0000-0000-000000000000") is None
    assert client.uploads == uploads


def test_the_first_write_requires_the_object_to_be_absent(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = FakeGcsClient()
    seen: list[int | None] = []
    original = FakeGcsBlob.upload_from_string

    def spy(self, data, content_type="text/plain", if_generation_match=None, **kwargs):
        seen.append(if_generation_match)
        return original(self, data, content_type, if_generation_match, **kwargs)

    monkeypatch.setattr(FakeGcsBlob, "upload_from_string", spy)
    store = make_store(client)
    store.find_or_create_person("Ada")
    after_first = client.objects[(BUCKET, DEFAULT_OBJECT)].generation
    store.find_or_create_person("Grace")
    assert seen == [0, after_first]


def test_retries_after_a_stale_generation_and_keeps_both_writes() -> None:
    client = FakeGcsClient()
    sleeps: list[float] = []
    store = make_store(client, sleeps)
    other = make_store(client)
    store.find_or_create_person("Ada")

    def other_writer_first(_blob: FakeGcsBlob) -> None:
        client.before_upload = None
        other.find_or_create_person("Grace")

    client.before_upload = other_writer_first
    store.save_schedule("[]", 0, "admin")

    assert len(sleeps) == 1
    assert [person.name for person in store.list_people()] == ["Ada", "Grace"]
    assert store.load_schedule().raw == "[]"


def test_a_merge_that_races_another_steal_keeps_both_writes() -> None:
    client = FakeGcsClient()
    sleeps: list[float] = []
    store = make_store(client, sleeps)
    other = make_store(client)
    away = store.find_or_create_person("Adaa")
    keep = store.find_or_create_person("Ada")

    def other_writer_first(_blob: FakeGcsBlob) -> None:
        client.before_upload = None
        other.record_steal(Steal(hat_id="wizard", user_id=away.id, stolen_at=AT), "admin")

    client.before_upload = other_writer_first
    store.merge_people(away.id, keep.id)

    assert len(sleeps) == 1
    assert [person.id for person in store.list_people()] == [keep.id]
    # The racing steal was written against the pre-merge data, and the retry
    # read it back and reassigned it with the rest.
    assert [row.person_id for row in store.list_steal_log()] == [keep.id]


def test_retries_a_stale_first_save_against_the_new_version() -> None:
    client = FakeGcsClient()
    store = make_store(client)
    other = make_store(client)

    def other_saves_first(_blob: FakeGcsBlob) -> None:
        client.before_upload = None
        assert other.save_schedule("[1]", 0, "other") is True

    client.before_upload = other_saves_first
    assert store.save_schedule("[]", 0, "admin") is False
    assert store.load_schedule().raw == "[1]"
    assert store.load_schedule().version == 1


def test_raises_after_the_retry_limit() -> None:
    client = FakeGcsClient()
    sleeps: list[float] = []
    store = make_store(client, sleeps)
    store.find_or_create_person("Ada")
    uploads = client.uploads

    def always_someone_else(blob: FakeGcsBlob) -> None:
        client.write(BUCKET, blob.name, client.objects[(BUCKET, blob.name)].data, None)

    client.before_upload = always_someone_else
    with pytest.raises(PreconditionFailed):
        store.find_or_create_person("Grace")

    assert MAX_RETRIES == 5
    assert client.uploads - uploads == MAX_RETRIES + 1
    assert len(sleeps) == MAX_RETRIES
    client.before_upload = None
    assert [person.name for person in store.list_people()] == ["Ada"]


def test_a_merge_that_loses_every_retry_raises_concurrent_write() -> None:
    client = FakeGcsClient()
    store = make_store(client)
    away = store.find_or_create_person("Adaa")
    keep = store.find_or_create_person("Ada")

    def always_someone_else(blob: FakeGcsBlob) -> None:
        client.write(BUCKET, blob.name, client.objects[(BUCKET, blob.name)].data, None)

    client.before_upload = always_someone_else
    with pytest.raises(ConcurrentWrite):
        store.merge_people(away.id, keep.id)

    client.before_upload = None
    assert {person.id for person in store.list_people()} == {away.id, keep.id}


def test_open_store_picks_gcs_for_a_data_bucket() -> None:
    store = open_store(
        database_url=None,
        data_bucket="hat-data",
        data_object="custom.json",
        sqlite_path="/nonexistent/should-not-be-touched.db",
        schedule_override="[]",
    )
    assert isinstance(store, GcsJsonHatStore)
    assert store.bucket_name == "hat-data"
    assert store.object_name == "custom.json"
    assert store.load_schedule().raw == "[]"


def test_open_store_prefers_a_database_url_to_a_data_bucket(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("hat_tricks.store.sql.create_schema", lambda engine: None)
    store = open_store(
        database_url="postgres://user:pw@db.example.com/hats",
        data_bucket="hat-data",
        sqlite_path="/nonexistent/should-not-be-touched.db",
        schedule_override=None,
    )
    assert isinstance(store, SqlHatStore)
    assert store.engine.dialect.name == "postgresql"
