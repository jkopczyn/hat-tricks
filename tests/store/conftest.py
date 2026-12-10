"""Backends for the store contract tests.

Every contract test runs against four backends: the in-memory fake, SQLite in
a temporary directory, the GCS JSON store on a fake GCS client, and Postgres.
The Postgres parameter is skipped unless HAT_TRICKS_TEST_DATABASE_URL names a
reachable server; each test gets its own Postgres schema so the tests do not
see each other's rows.
"""

import os
import uuid
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from pathlib import Path

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine

from hat_tricks.store.gcs_json import GcsJsonHatStore
from hat_tricks.store.sql import (
    SqlHatStore,
    create_schema,
    create_sqlite_engine,
    normalize_database_url,
)
from hat_tricks.store.types import HatStore
from tests.fakes import FakeGcsClient, MemoryHatStore

TEST_DATABASE_URL = os.environ.get("HAT_TRICKS_TEST_DATABASE_URL")


@dataclass
class Backend:
    """One store backend, and a way to open more stores on the same data."""

    name: str
    make: Callable[..., HatStore]
    sqlite_path: Path | None = None
    gcs_client: FakeGcsClient | None = None
    engines: list[Engine] = field(default_factory=list)


@pytest.fixture(params=["memory", "sqlite", "gcs_json", "postgres"])
def backend(request: pytest.FixtureRequest, tmp_path: Path) -> Iterator[Backend]:
    if request.param == "memory":
        yield Backend(
            name="memory",
            make=lambda schedule_override=None: MemoryHatStore(schedule_override=schedule_override),
        )
        return

    if request.param == "gcs_json":
        client = FakeGcsClient()
        yield Backend(
            name="gcs_json",
            make=lambda schedule_override=None: GcsJsonHatStore(
                "hat-data",
                client=client,
                schedule_override=schedule_override,
                sleep=lambda _seconds: None,
            ),
            gcs_client=client,
        )
        return

    if request.param == "sqlite":
        path = tmp_path / "nested" / "hat-tricks.db"
        result = Backend(name="sqlite", make=lambda schedule_override=None: None, sqlite_path=path)

        def make_sqlite(schedule_override: str | None = None) -> HatStore:
            engine = create_sqlite_engine(path)
            result.engines.append(engine)
            create_schema(engine)
            return SqlHatStore(engine, schedule_override=schedule_override)

        result.make = make_sqlite
        yield result
        for engine in result.engines:
            engine.dispose()
        return

    if not TEST_DATABASE_URL:
        pytest.skip("set HAT_TRICKS_TEST_DATABASE_URL to run the Postgres contract tests")

    url = normalize_database_url(TEST_DATABASE_URL)
    schema_name = "test_" + uuid.uuid4().hex
    admin = create_engine(url)
    with admin.begin() as conn:
        conn.execute(text(f'CREATE SCHEMA "{schema_name}"'))
    result = Backend(name="postgres", make=lambda schedule_override=None: None)

    def make_postgres(schedule_override: str | None = None) -> HatStore:
        engine = create_engine(
            url, connect_args={"options": f"-csearch_path={schema_name}"}, pool_pre_ping=True
        )
        result.engines.append(engine)
        create_schema(engine)
        return SqlHatStore(engine, schedule_override=schedule_override)

    result.make = make_postgres
    yield result
    for engine in result.engines:
        engine.dispose()
    with admin.begin() as conn:
        conn.execute(text(f'DROP SCHEMA "{schema_name}" CASCADE'))
    admin.dispose()


@pytest.fixture
def store(backend: Backend) -> HatStore:
    return backend.make()
