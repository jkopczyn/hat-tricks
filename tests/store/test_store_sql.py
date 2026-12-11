"""Behavior of the SQL store that only the database has: locking, constraints.

These tests use a SQLite file in tmp_path. They need no server and no network.
"""

import sqlite3
import threading
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path

import pytest
from sqlalchemy import delete, insert
from sqlalchemy.exc import IntegrityError

from hat_tricks.photos.types import new_photo_id
from hat_tricks.score import Steal
from hat_tricks.store import open_store
from hat_tricks.store.schema import hat_steals, hats, person
from hat_tricks.store.sql import SqlHatStore, create_schema, create_sqlite_engine
from hat_tricks.timeutil import utc_now

AT = datetime(2020, 1, 3, 22, 0, tzinfo=UTC)
STEALS_PER_WRITER = 25


def open_sqlite_store(path: Path) -> SqlHatStore:
    engine = create_sqlite_engine(path)
    create_schema(engine)
    return SqlHatStore(engine)


def test_two_writers_keep_every_steal(tmp_path: Path) -> None:
    path = tmp_path / "hat-tricks.db"
    setup = open_sqlite_store(path)
    thief = setup.find_or_create_person("Ada")
    writers = [open_sqlite_store(path), open_sqlite_store(path)]
    failures: list[BaseException] = []

    def write(store: SqlHatStore) -> None:
        try:
            for _ in range(STEALS_PER_WRITER):
                store.record_steal(Steal(hat_id="wizard", user_id=thief.id, stolen_at=AT), "admin")
        except BaseException as error:  # noqa: BLE001 - reported from the main thread
            failures.append(error)

    threads = [threading.Thread(target=write, args=(store,)) for store in writers]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert failures == []
    assert len(setup.list_steal_log()) == 2 * STEALS_PER_WRITER
    for store in [setup, *writers]:
        store.engine.dispose()


def test_reads_work_while_another_connection_holds_a_write_transaction(
    tmp_path: Path,
) -> None:
    path = tmp_path / "hat-tricks.db"
    store = open_sqlite_store(path)
    thief = store.find_or_create_person("Ada")
    store.record_steal(Steal(hat_id="wizard", user_id=thief.id, stolen_at=AT), "admin")
    store.save_schedule("[]", 0, "admin")

    writer = sqlite3.connect(path, isolation_level=None, timeout=0)
    try:
        writer.execute("BEGIN IMMEDIATE")
        writer.execute("UPDATE person SET name = 'Ada' WHERE id = ?", (thief.id,))
        started = time.monotonic()
        assert len(store.load_steals().steals) == 1
        assert len(store.list_steal_log()) == 1
        assert [found.name for found in store.list_people()] == ["Ada"]
        assert store.load_schedule().version == 1
        # A read that took the writer lock would wait out the busy timeout.
        assert time.monotonic() - started < 1
    finally:
        writer.execute("ROLLBACK")
        writer.close()
    store.engine.dispose()


def test_accepts_a_steal_of_a_hat_added_after_the_schema_was_created(tmp_path: Path) -> None:
    # Hats are rows now, so the database has no list of valid hat ids.
    store = open_sqlite_store(tmp_path / "hat-tricks.db")
    thief = store.find_or_create_person("Ada")
    hat = store.add_hat("Woven sombrero", new_photo_id())
    with store.engine.begin() as connection:
        connection.execute(
            insert(hat_steals).values(
                id=str(uuid.uuid4()),
                hat_id=hat.id,
                person_id=thief.id,
                stolen_at=AT,
                recorded_by="admin",
                photo_id=None,
                created_at=utc_now(),
            )
        )
    assert [row.hat_id for row in store.list_steal_log()] == [hat.id]
    store.engine.dispose()


def test_keeps_hat_ids_unique_at_the_database(tmp_path: Path) -> None:
    store = open_sqlite_store(tmp_path / "hat-tricks.db")
    store.add_hat("Woven sombrero", new_photo_id())
    with pytest.raises(IntegrityError), store.engine.begin() as connection:
        connection.execute(
            insert(hats).values(
                id="woven-sombrero",
                name="Another sombrero",
                photo_id=new_photo_id(),
                added_by=None,
                added_at=utc_now(),
            )
        )
    store.engine.dispose()


def test_deleting_a_person_deletes_their_steals(tmp_path: Path) -> None:
    store = open_sqlite_store(tmp_path / "hat-tricks.db")
    thief = store.find_or_create_person("Ada")
    store.record_steal(Steal(hat_id="wizard", user_id=thief.id, stolen_at=AT), "admin")
    assert len(store.list_steal_log()) == 1
    with store.engine.begin() as connection:
        connection.execute(delete(person).where(person.c.id == thief.id))
    assert store.list_steal_log() == []
    store.engine.dispose()


def test_open_store_picks_postgres_for_a_database_url(monkeypatch: pytest.MonkeyPatch) -> None:
    created: list[object] = []
    monkeypatch.setattr("hat_tricks.store.sql.create_schema", lambda engine: created.append(engine))
    store = open_store(
        database_url="postgres://user:pw@db.example.com:5432/hats?sslmode=require",
        sqlite_path="/nonexistent/should-not-be-touched.db",
        schedule_override=None,
    )
    assert isinstance(store, SqlHatStore)
    assert store.engine.dialect.name == "postgresql"
    assert store.engine.dialect.driver == "psycopg"
    assert store.engine.url.query.get("sslmode") == "require"
    assert created == [store.engine]


def test_open_store_defaults_to_sqlite(tmp_path: Path) -> None:
    path = tmp_path / "nested" / "hat-tricks.db"
    store = open_store(database_url=None, sqlite_path=str(path), schedule_override="[]")
    assert isinstance(store, SqlHatStore)
    assert store.engine.dialect.name == "sqlite"
    assert store.load_schedule().raw == "[]"
    assert path.exists()
    store.engine.dispose()
