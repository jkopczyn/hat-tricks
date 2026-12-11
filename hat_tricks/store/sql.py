"""The SQL HatStore, plus the SQLite and Postgres engines it runs on.

One implementation serves both databases. The differences are in the engines:
SQLite needs the pragmas and the BEGIN IMMEDIATE recipe below so that two
processes writing the same file wait for each other while reads use a plain
deferred BEGIN and never wait for a writer, and Postgres needs an
advisory lock around the first create_all so two instances starting together
do not race.
"""

import threading
import uuid
from datetime import datetime, timedelta
from pathlib import Path

from sqlalchemy import create_engine, delete, event, insert, select, text, update
from sqlalchemy.dialects.postgresql import insert as postgres_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.engine import Connection, Engine
from sqlalchemy.exc import IntegrityError

from hat_tricks.hats import HAT_ID_MAX
from hat_tricks.score import Steal
from hat_tricks.store.schema import (
    SCHEDULE_ROW_ID,
    hat_bonuses,
    hat_schedule,
    hat_steals,
    hats,
    metadata,
    person,
)
from hat_tricks.store.types import (
    NAME_MAX,
    BonusRow,
    DuplicateHat,
    HatRow,
    LoadedSteals,
    Person,
    StealLogRow,
    StoredSchedule,
    hats_with_builtins,
    name_key,
    new_hat_name_and_id,
    normalize_name,
    public_name,
)
from hat_tricks.timeutil import utc_now

# An arbitrary constant, so that every instance of this app takes the same
# advisory lock while it creates the schema.
CREATE_SCHEMA_LOCK = 727274

# The execution option that marks a transaction as a write. On SQLite such a
# transaction starts with BEGIN IMMEDIATE; Postgres ignores the option.
WRITE_OPTION = "hat_tricks_write"


def writing(engine: Engine) -> Engine:
    """The same engine, with its transactions marked as writes."""
    return engine.execution_options(**{WRITE_OPTION: True})


def normalize_database_url(url: str) -> str:
    """Point a plain Postgres URL at the psycopg driver. Other URLs pass through."""
    for prefix in ("postgresql://", "postgres://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url[len(prefix) :]
    return url


def create_sqlite_engine(path: str | Path) -> Engine:
    """An engine on a SQLite file, with the parent directory created."""
    file = Path(path)
    file.parent.mkdir(parents=True, exist_ok=True)
    engine = create_engine(f"sqlite:///{file}")

    @event.listens_for(engine, "connect")
    def _configure_connection(dbapi_connection, _record) -> None:  # type: ignore[no-untyped-def]
        # pysqlite's own transaction handling gets in the way of the
        # BEGIN IMMEDIATE below, so turn it off and let SQLAlchemy drive.
        dbapi_connection.isolation_level = None
        cursor = dbapi_connection.cursor()
        try:
            cursor.execute("PRAGMA journal_mode=WAL")
            cursor.execute("PRAGMA busy_timeout=5000")
            cursor.execute("PRAGMA foreign_keys=ON")
        finally:
            cursor.close()

    @event.listens_for(engine, "begin")
    def _begin(connection) -> None:  # type: ignore[no-untyped-def]
        # A write takes the write lock at the start of the transaction, so
        # that two writers wait for each other instead of failing to upgrade
        # a read lock part way through. A read takes no lock until it reads,
        # and under WAL it never waits for a writer.
        if connection.get_execution_options().get(WRITE_OPTION):
            connection.exec_driver_sql("BEGIN IMMEDIATE")
        else:
            connection.exec_driver_sql("BEGIN")

    return engine


def create_postgres_engine(url: str) -> Engine:
    """An engine on Postgres, for a URL in any of the usual spellings."""
    return create_engine(
        normalize_database_url(url), pool_pre_ping=True, pool_size=5, max_overflow=5
    )


OLD_HAT_ID_CHECK = "hat_steals_hat_id_known"


def _widen_hat_steals(connection: Connection) -> None:
    """Take the built-in hat ids out of the hat_steals definition.

    A database an earlier version of this app created has a check constraint
    on hat_id listing the six built-in hats, and a hat_id only 16 characters
    wide. Either one would refuse a steal of a hat an admin added. create_all
    leaves a table that already exists alone, so the change is made here.
    """
    if connection.dialect.name == "postgresql":
        connection.execute(
            text(f"ALTER TABLE hat_steals DROP CONSTRAINT IF EXISTS {OLD_HAT_ID_CHECK}")
        )
        width = connection.execute(
            text(
                "SELECT character_maximum_length FROM information_schema.columns "
                "WHERE table_name = 'hat_steals' AND column_name = 'hat_id'"
            )
        ).scalar()
        if width is not None and width < HAT_ID_MAX:
            connection.execute(
                text(f"ALTER TABLE hat_steals ALTER COLUMN hat_id TYPE VARCHAR({HAT_ID_MAX})")
            )
        return

    # SQLite cannot drop a check constraint, so the table is rebuilt. Its
    # declared widths are not enforced, so only the constraint matters.
    definition = connection.execute(
        text("SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'hat_steals'")
    ).scalar()
    if definition is None or OLD_HAT_ID_CHECK not in definition:
        return
    columns = ", ".join(column.name for column in hat_steals.columns)
    # The rename would carry the index over to the old table under the name
    # the new one needs.
    connection.execute(text("DROP INDEX IF EXISTS hat_steals_hat_stolen_at_idx"))
    connection.execute(text("ALTER TABLE hat_steals RENAME TO hat_steals_old"))
    hat_steals.create(connection)
    connection.execute(
        text(f"INSERT INTO hat_steals ({columns}) SELECT {columns} FROM hat_steals_old")
    )
    connection.execute(text("DROP TABLE hat_steals_old"))


def create_schema(engine: Engine) -> None:
    """Create the tables if they are missing, and upgrade hat_steals if it is
    one an earlier version of the app created."""
    with writing(engine).begin() as connection:
        if connection.dialect.name == "postgresql":
            connection.execute(text(f"SELECT pg_advisory_xact_lock({CREATE_SCHEMA_LOCK})"))
        has_steals = engine.dialect.has_table(connection, "hat_steals")
        metadata.create_all(connection)
        if has_steals:
            _widen_hat_steals(connection)


class SqlHatStore:
    """A HatStore on SQLite or Postgres."""

    def __init__(self, engine: Engine, schedule_override: str | None = None) -> None:
        self.engine = engine
        self._write_engine = writing(engine)
        self._schedule_override = schedule_override
        self._clock_lock = threading.Lock()
        self._last_created_at: datetime | None = None

    def _created_at(self) -> datetime:
        """A creation time that is later than every earlier one from this store.

        load_steals and list_steal_log break a tie on stolen_at with
        created_at, and two steals recorded in the same microsecond would
        otherwise fall back to comparing random ids.
        """
        with self._clock_lock:
            now = utc_now()
            if self._last_created_at is not None and now <= self._last_created_at:
                now = self._last_created_at + timedelta(microseconds=1)
            self._last_created_at = now
            return now

    def _insert(self):  # type: ignore[no-untyped-def]
        """The dialect's INSERT, which has ON CONFLICT."""
        if self.engine.dialect.name == "postgresql":
            return postgres_insert
        return sqlite_insert

    def list_hats(self) -> list[HatRow]:
        query = select(
            hats.c.id, hats.c.name, hats.c.photo_id, hats.c.added_by, hats.c.added_at
        ).order_by(hats.c.added_at, hats.c.id)
        with self.engine.connect() as connection:
            added = [
                HatRow(
                    id=row.id,
                    name=row.name,
                    photo_id=row.photo_id,
                    added_by=row.added_by,
                    added_at=row.added_at,
                )
                for row in connection.execute(query)
            ]
        return hats_with_builtins(added)

    def add_hat(self, name: str, photo_id: str, added_by: str | None = None) -> HatRow:
        normalized, hat_id = new_hat_name_and_id(name, self.list_hats())
        row = HatRow(
            id=hat_id,
            name=normalized,
            photo_id=photo_id,
            added_by=added_by,
            added_at=self._created_at(),
        )
        try:
            with self._write_engine.begin() as connection:
                connection.execute(
                    insert(hats).values(
                        id=row.id,
                        name=row.name,
                        photo_id=row.photo_id,
                        added_by=row.added_by,
                        added_at=row.added_at,
                    )
                )
        except IntegrityError as error:
            # Another writer took the id between the check above and here.
            raise DuplicateHat(f"a hat already has the id {hat_id!r}") from error
        return row

    def load_steals(self) -> LoadedSteals:
        query = (
            select(
                hat_steals.c.hat_id,
                hat_steals.c.person_id,
                hat_steals.c.stolen_at,
                person.c.name,
            )
            .join(person, person.c.id == hat_steals.c.person_id)
            .order_by(hat_steals.c.stolen_at, hat_steals.c.created_at, hat_steals.c.id)
        )
        steals: list[Steal] = []
        names: dict[str, str] = {}
        with self.engine.connect() as connection:
            for row in connection.execute(query):
                steals.append(
                    Steal(hat_id=row.hat_id, user_id=row.person_id, stolen_at=row.stolen_at)
                )
                names[row.person_id] = public_name(row.name)
        return LoadedSteals(steals=steals, names=names)

    def list_steal_log(self) -> list[StealLogRow]:
        query = (
            select(
                hat_steals.c.id,
                hat_steals.c.hat_id,
                hat_steals.c.person_id,
                person.c.name,
                hat_steals.c.stolen_at,
                hat_steals.c.recorded_by,
                hat_steals.c.photo_id,
            )
            .join(person, person.c.id == hat_steals.c.person_id)
            .order_by(
                hat_steals.c.stolen_at.desc(),
                hat_steals.c.created_at.desc(),
                hat_steals.c.id.desc(),
            )
        )
        rows: list[StealLogRow] = []
        with self.engine.connect() as connection:
            for row in connection.execute(query):
                rows.append(
                    StealLogRow(
                        id=row.id,
                        hat_id=row.hat_id,
                        person_id=row.person_id,
                        thief=row.name,
                        stolen_at=row.stolen_at,
                        recorded_by=row.recorded_by,
                        photo_id=row.photo_id,
                    )
                )
        return rows

    def list_people(self) -> list[Person]:
        query = select(person.c.id, person.c.name)
        with self.engine.connect() as connection:
            people = [Person(id=row.id, name=row.name) for row in connection.execute(query)]
        # Sorted in Python so that the order matches the in-memory store
        # whatever collation the database has.
        return sorted(people, key=lambda found: found.name.casefold())

    def find_or_create_person(self, name: str) -> Person:
        normalized = normalize_name(name)
        if not normalized:
            raise ValueError("a name is required")
        if len(normalized) > NAME_MAX:
            raise ValueError(f"a name may be at most {NAME_MAX} characters")
        key = name_key(name)
        statement = (
            self._insert()(person)
            .values(
                id=str(uuid.uuid4()),
                name=normalized,
                name_key=key,
                created_at=self._created_at(),
            )
            .on_conflict_do_nothing(index_elements=[person.c.name_key])
        )
        with self._write_engine.begin() as connection:
            connection.execute(statement)
            row = connection.execute(
                select(person.c.id, person.c.name).where(person.c.name_key == key)
            ).one()
        return Person(id=row.id, name=row.name)

    def record_steal(self, steal: Steal, recorded_by: str, photo_id: str | None = None) -> str:
        if steal.stolen_at.tzinfo is None:
            raise ValueError("stolen_at must be timezone-aware")
        steal_id = str(uuid.uuid4())
        statement = insert(hat_steals).values(
            id=steal_id,
            hat_id=steal.hat_id,
            person_id=steal.user_id,
            stolen_at=steal.stolen_at,
            recorded_by=recorded_by,
            photo_id=photo_id,
            created_at=self._created_at(),
        )
        with self._write_engine.begin() as connection:
            connection.execute(statement)
        return steal_id

    def delete_steal(self, steal_id: str) -> StealLogRow | None:
        query = (
            select(
                hat_steals.c.id,
                hat_steals.c.hat_id,
                hat_steals.c.person_id,
                person.c.name,
                hat_steals.c.stolen_at,
                hat_steals.c.recorded_by,
                hat_steals.c.photo_id,
            )
            .join(person, person.c.id == hat_steals.c.person_id)
            .where(hat_steals.c.id == steal_id)
        )
        with self._write_engine.begin() as connection:
            row = connection.execute(query).one_or_none()
            if row is None:
                return None
            connection.execute(delete(hat_steals).where(hat_steals.c.id == steal_id))
        return StealLogRow(
            id=row.id,
            hat_id=row.hat_id,
            person_id=row.person_id,
            thief=row.name,
            stolen_at=row.stolen_at,
            recorded_by=row.recorded_by,
            photo_id=row.photo_id,
        )

    def _bonus_query(self):  # type: ignore[no-untyped-def]
        return (
            select(
                hat_bonuses.c.id,
                hat_bonuses.c.person_id,
                person.c.name,
                hat_bonuses.c.points,
                hat_bonuses.c.reason,
                hat_bonuses.c.awarded_at,
                hat_bonuses.c.recorded_by,
            )
            .join(person, person.c.id == hat_bonuses.c.person_id)
            .order_by(
                hat_bonuses.c.awarded_at.desc(),
                hat_bonuses.c.created_at.desc(),
                hat_bonuses.c.id.desc(),
            )
        )

    @staticmethod
    def _bonus_row(row) -> BonusRow:  # type: ignore[no-untyped-def]
        return BonusRow(
            id=row.id,
            person_id=row.person_id,
            person=row.name,
            points=row.points,
            reason=row.reason,
            awarded_at=row.awarded_at,
            recorded_by=row.recorded_by,
        )

    def list_bonuses(self) -> list[BonusRow]:
        with self.engine.connect() as connection:
            return [self._bonus_row(row) for row in connection.execute(self._bonus_query())]

    def record_bonus(
        self,
        person_id: str,
        points: int,
        reason: str,
        awarded_at: datetime,
        recorded_by: str | None = None,
    ) -> str:
        if awarded_at.tzinfo is None:
            raise ValueError("awarded_at must be timezone-aware")
        bonus_id = str(uuid.uuid4())
        statement = insert(hat_bonuses).values(
            id=bonus_id,
            person_id=person_id,
            points=points,
            reason=reason,
            awarded_at=awarded_at,
            recorded_by=recorded_by,
            created_at=self._created_at(),
        )
        with self._write_engine.begin() as connection:
            found = connection.execute(
                select(person.c.id).where(person.c.id == person_id)
            ).one_or_none()
            if found is None:
                raise ValueError(f"no person with id {person_id!r}")
            connection.execute(statement)
        return bonus_id

    def delete_bonus(self, bonus_id: str) -> BonusRow | None:
        with self._write_engine.begin() as connection:
            row = connection.execute(
                self._bonus_query().where(hat_bonuses.c.id == bonus_id)
            ).one_or_none()
            if row is None:
                return None
            connection.execute(delete(hat_bonuses).where(hat_bonuses.c.id == bonus_id))
        return self._bonus_row(row)

    def load_schedule(self) -> StoredSchedule:
        if self._schedule_override is not None:
            return StoredSchedule(raw=self._schedule_override, version=0)
        query = select(hat_schedule.c.shifts, hat_schedule.c.version).where(
            hat_schedule.c.id == SCHEDULE_ROW_ID
        )
        with self.engine.connect() as connection:
            row = connection.execute(query).one_or_none()
        if row is None:
            return StoredSchedule(raw=None, version=0)
        return StoredSchedule(raw=row.shifts, version=row.version)

    def save_schedule(self, json_text: str, expected_version: int, updated_by: str) -> bool:
        if self._schedule_override is not None:
            return False
        now = utc_now()
        with self._write_engine.begin() as connection:
            changed = connection.execute(
                update(hat_schedule)
                .where(
                    hat_schedule.c.id == SCHEDULE_ROW_ID,
                    hat_schedule.c.version == expected_version,
                )
                .values(
                    shifts=json_text,
                    version=expected_version + 1,
                    updated_by=updated_by,
                    updated_at=now,
                )
            ).rowcount
            if changed:
                return True
            if expected_version != 0:
                # Nothing to update and this is not a first save, so either the
                # row is missing or someone else has moved the version on.
                return False
            # psycopg reports rowcount -1 for an INSERT that the conflict
            # clause skipped, so ask the database which rows it wrote.
            inserted = connection.execute(
                self._insert()(hat_schedule)
                .values(
                    id=SCHEDULE_ROW_ID,
                    shifts=json_text,
                    version=1,
                    updated_by=updated_by,
                    updated_at=now,
                )
                .on_conflict_do_nothing(index_elements=[hat_schedule.c.id])
                .returning(hat_schedule.c.id)
            ).all()
        return len(inserted) == 1
