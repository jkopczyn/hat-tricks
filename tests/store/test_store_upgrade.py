"""Opening a database an earlier version of the app created.

Hats used to be a fixed six, and hat_steals had a check constraint listing
their ids and a hat_id column 16 characters wide. These tests build that table
and check that create_schema leaves it able to hold a steal of a hat an admin
added, without losing the steals it already had.

They run on SQLite, where a check constraint can only be dropped by rebuilding
the table, and on Postgres when HAT_TRICKS_TEST_DATABASE_URL names a server.
"""

import os
import uuid
from collections.abc import Callable, Iterator
from datetime import UTC, datetime
from pathlib import Path

import pytest
from sqlalchemy import (
    CheckConstraint,
    Column,
    ForeignKey,
    Index,
    MetaData,
    String,
    Table,
    Text,
    create_engine,
    inspect,
    text,
)
from sqlalchemy.engine import Engine

from hat_tricks.hats import HAT_ID_MAX, HAT_IDS
from hat_tricks.photos.types import new_photo_id
from hat_tricks.score import Steal
from hat_tricks.store.schema import (
    PHOTO_ID_LENGTH,
    UUID_LENGTH,
    UtcDateTime,
    person,
)
from hat_tricks.store.sql import (
    OLD_HAT_ID_CHECK,
    SqlHatStore,
    create_schema,
    create_sqlite_engine,
    normalize_database_url,
)

TEST_DATABASE_URL = os.environ.get("HAT_TRICKS_TEST_DATABASE_URL")

AT = datetime(2020, 1, 3, 22, 0, tzinfo=UTC)
INDEX_NAME = "hat_steals_hat_stolen_at_idx"

# hat_steals as the app created it before hats became rows, in its own
# MetaData so that create_schema still sees the current definition.
_old = MetaData()
Table("person", _old, Column("id", String(UUID_LENGTH), primary_key=True))
old_hat_steals = Table(
    "hat_steals",
    _old,
    Column("id", String(UUID_LENGTH), primary_key=True),
    Column("hat_id", String(16), nullable=False),
    Column(
        "person_id",
        String(UUID_LENGTH),
        ForeignKey("person.id", ondelete="CASCADE"),
        nullable=False,
    ),
    Column("stolen_at", UtcDateTime, nullable=False),
    Column("recorded_by", Text, nullable=True),
    Column("photo_id", String(PHOTO_ID_LENGTH), nullable=True),
    Column("created_at", UtcDateTime, nullable=False),
    CheckConstraint(
        "hat_id IN (" + ", ".join(f"'{hat_id}'" for hat_id in HAT_IDS) + ")",
        name=OLD_HAT_ID_CHECK,
    ),
    Index(INDEX_NAME, "hat_id", "stolen_at"),
)

# A name whose id is as long as a hat id can be, to show the column is wide
# enough for one.
LONG_NAME = "x" * HAT_ID_MAX

MakeEngine = Callable[[], Engine]


@pytest.fixture(params=["sqlite", "postgres"])
def engines(request: pytest.FixtureRequest, tmp_path: Path) -> Iterator[MakeEngine]:
    """A factory for engines on one empty database with no tables in it."""
    made: list[Engine] = []

    if request.param == "sqlite":
        path = tmp_path / "hat-tricks.db"

        def make_sqlite() -> Engine:
            engine = create_sqlite_engine(path)
            made.append(engine)
            return engine

        yield make_sqlite
        for engine in made:
            engine.dispose()
        return

    if not TEST_DATABASE_URL:
        pytest.skip("set HAT_TRICKS_TEST_DATABASE_URL to run the Postgres upgrade tests")

    url = normalize_database_url(TEST_DATABASE_URL)
    schema_name = "test_" + uuid.uuid4().hex
    admin = create_engine(url)
    with admin.begin() as connection:
        connection.execute(text(f'CREATE SCHEMA "{schema_name}"'))

    def make_postgres() -> Engine:
        engine = create_engine(
            url, connect_args={"options": f"-csearch_path={schema_name}"}, pool_pre_ping=True
        )
        made.append(engine)
        return engine

    yield make_postgres
    for engine in made:
        engine.dispose()
    with admin.begin() as connection:
        connection.execute(text(f'DROP SCHEMA "{schema_name}" CASCADE'))
    admin.dispose()


def old_database(make_engine: MakeEngine) -> None:
    """Create the tables as the version before added hats left them."""
    engine = make_engine()
    with engine.begin() as connection:
        person.create(connection)
        old_hat_steals.create(connection)


def opened(make_engine: MakeEngine) -> SqlHatStore:
    engine = make_engine()
    create_schema(engine)
    return SqlHatStore(engine)


def test_takes_a_steal_of_an_added_hat(engines: MakeEngine) -> None:
    old_database(engines)

    store = opened(engines)
    hat = store.add_hat("Woven sombrero", new_photo_id())
    thief = store.find_or_create_person("Ada")
    store.record_steal(Steal(hat_id=hat.id, user_id=thief.id, stolen_at=AT), "admin")

    assert [row.hat_id for row in store.list_steal_log()] == [hat.id]


def test_takes_a_steal_of_a_hat_whose_id_is_as_long_as_the_limit(engines: MakeEngine) -> None:
    old_database(engines)

    store = opened(engines)
    hat = store.add_hat(LONG_NAME, new_photo_id())
    assert len(hat.id) == HAT_ID_MAX
    thief = store.find_or_create_person("Ada")
    store.record_steal(Steal(hat_id=hat.id, user_id=thief.id, stolen_at=AT), "admin")

    assert [row.hat_id for row in store.list_steal_log()] == [hat.id]


def test_keeps_the_steals_the_old_table_had(engines: MakeEngine) -> None:
    old_database(engines)
    before = opened(engines)
    thief = before.find_or_create_person("Ada")
    before.record_steal(Steal(hat_id="wizard", user_id=thief.id, stolen_at=AT), "admin")

    store = opened(engines)

    (row,) = store.list_steal_log()
    assert (row.hat_id, row.thief, row.recorded_by, row.stolen_at) == ("wizard", "Ada", "admin", AT)


def test_keeps_the_index_the_steal_queries_use(engines: MakeEngine) -> None:
    old_database(engines)

    store = opened(engines)

    indexes = inspect(store.engine).get_indexes("hat_steals")
    assert INDEX_NAME in {index["name"] for index in indexes}


def test_leaves_a_database_this_version_created_alone(engines: MakeEngine) -> None:
    first = opened(engines)
    thief = first.find_or_create_person("Ada")
    first.record_steal(Steal(hat_id="wizard", user_id=thief.id, stolen_at=AT), "admin")
    hat = first.add_hat("Woven sombrero", new_photo_id())

    store = opened(engines)

    assert [row.hat_id for row in store.list_steal_log()] == ["wizard"]
    assert store.list_hats()[-1].id == hat.id
