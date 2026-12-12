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
from collections.abc import Sequence
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from sqlalchemy import and_, create_engine, delete, event, insert, or_, select, text, update
from sqlalchemy.dialects.postgresql import insert as postgres_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.engine import Engine

from hat_tricks.hats import is_hat_id
from hat_tricks.score import Steal
from hat_tricks.store.schema import (
    SCHEDULE_ROW_ID,
    hat_schedule,
    hat_steals,
    metadata,
    mid_selfie_claim,
    person,
)
from hat_tricks.store.types import (
    NAME_MAX,
    ClassifierVerdict,
    DecidedBy,
    LoadedSteals,
    MidSelfieClaim,
    MidSelfieStatus,
    Person,
    PreviousSteal,
    StealLogRow,
    StoredSchedule,
    check_claim_fields,
    name_key,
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


def create_schema(engine: Engine) -> None:
    """Create the tables if they are missing."""
    with writing(engine).begin() as connection:
        if connection.dialect.name == "postgresql":
            connection.execute(text(f"SELECT pg_advisory_xact_lock({CREATE_SCHEMA_LOCK})"))
        metadata.create_all(connection)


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
                if not is_hat_id(row.hat_id):
                    # The check constraint makes this unreachable; it narrows
                    # the type rather than filtering anything out.
                    continue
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
                if not is_hat_id(row.hat_id):
                    continue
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

    def merge_people(self, from_id: str, into_id: str) -> None:
        if from_id == into_id:
            raise ValueError("a person cannot be merged into itself")
        with self._write_engine.begin() as connection:
            found = {
                row.id
                for row in connection.execute(
                    select(person.c.id).where(person.c.id.in_([from_id, into_id]))
                )
            }
            for person_id in (from_id, into_id):
                if person_id not in found:
                    raise ValueError(f"no person with id {person_id!r}")
            connection.execute(
                update(hat_steals)
                .where(hat_steals.c.person_id == from_id)
                .values(person_id=into_id)
            )
            connection.execute(
                update(mid_selfie_claim)
                .where(mid_selfie_claim.c.victim_person_id == from_id)
                .values(victim_person_id=into_id)
            )
            connection.execute(delete(person).where(person.c.id == from_id))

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
        if not is_hat_id(row.hat_id):
            return None
        return StealLogRow(
            id=row.id,
            hat_id=row.hat_id,
            person_id=row.person_id,
            thief=row.name,
            stolen_at=row.stolen_at,
            recorded_by=row.recorded_by,
            photo_id=row.photo_id,
        )

    def previous_steal(self, steal_id: str) -> PreviousSteal | None:
        key_query = select(
            hat_steals.c.hat_id, hat_steals.c.stolen_at, hat_steals.c.created_at, hat_steals.c.id
        ).where(hat_steals.c.id == steal_id)
        with self.engine.connect() as connection:
            key = connection.execute(key_query).one_or_none()
            if key is None:
                return None
            # Everything of the same hat that sorts before this steal in the
            # (stolen_at, created_at, id) order the log uses, newest first.
            earlier = (
                hat_steals.c.stolen_at < key.stolen_at,
                and_(
                    hat_steals.c.stolen_at == key.stolen_at,
                    hat_steals.c.created_at < key.created_at,
                ),
                and_(
                    hat_steals.c.stolen_at == key.stolen_at,
                    hat_steals.c.created_at == key.created_at,
                    hat_steals.c.id < key.id,
                ),
            )
            row = connection.execute(
                select(
                    hat_steals.c.id,
                    hat_steals.c.person_id,
                    hat_steals.c.hat_id,
                    hat_steals.c.stolen_at,
                    hat_steals.c.created_at,
                    hat_steals.c.photo_id,
                )
                .where(hat_steals.c.hat_id == key.hat_id, or_(*earlier))
                .order_by(
                    hat_steals.c.stolen_at.desc(),
                    hat_steals.c.created_at.desc(),
                    hat_steals.c.id.desc(),
                )
                .limit(1)
            ).one_or_none()
        if row is None or not is_hat_id(row.hat_id):
            return None
        return PreviousSteal(
            id=row.id,
            person_id=row.person_id,
            hat_id=row.hat_id,
            stolen_at=row.stolen_at,
            created_at=row.created_at,
            photo_id=row.photo_id,
        )

    def record_mid_selfie_claim(
        self,
        *,
        steal_id: str,
        victim_person_id: str | None,
        status: MidSelfieStatus,
        classifier_verdict: ClassifierVerdict,
        decided_by: DecidedBy,
        decided_at: datetime,
    ) -> str:
        check_claim_fields(status, classifier_verdict, decided_by, decided_at)
        claim_id = str(uuid.uuid4())
        with self._write_engine.begin() as connection:
            found = connection.execute(
                select(hat_steals.c.id).where(hat_steals.c.id == steal_id)
            ).one_or_none()
            if found is None:
                raise ValueError(f"no steal with id {steal_id!r}")
            held = connection.execute(
                select(mid_selfie_claim.c.id).where(mid_selfie_claim.c.steal_id == steal_id)
            ).one_or_none()
            if held is not None:
                raise ValueError(f"steal {steal_id!r} already has a mid-selfie claim")
            if victim_person_id is not None:
                victim = connection.execute(
                    select(person.c.id).where(person.c.id == victim_person_id)
                ).one_or_none()
                if victim is None:
                    raise ValueError(f"no person with id {victim_person_id!r}")
            connection.execute(
                insert(mid_selfie_claim).values(
                    id=claim_id,
                    steal_id=steal_id,
                    victim_person_id=victim_person_id,
                    status=status,
                    classifier_verdict=classifier_verdict,
                    decided_by=decided_by,
                    decided_at=decided_at,
                    created_at=self._created_at(),
                )
            )
        return claim_id

    @staticmethod
    def _claim(row: Any) -> MidSelfieClaim:
        return MidSelfieClaim(
            id=row.id,
            steal_id=row.steal_id,
            victim_person_id=row.victim_person_id,
            status=row.status,
            classifier_verdict=row.classifier_verdict,
            decided_by=row.decided_by,
            decided_at=row.decided_at,
        )

    def list_mid_selfie_claims(self) -> list[MidSelfieClaim]:
        query = select(mid_selfie_claim).order_by(
            mid_selfie_claim.c.decided_at, mid_selfie_claim.c.id
        )
        with self.engine.connect() as connection:
            return [self._claim(row) for row in connection.execute(query)]

    def get_mid_selfie_claim(self, claim_id: str) -> MidSelfieClaim | None:
        query = select(mid_selfie_claim).where(mid_selfie_claim.c.id == claim_id)
        with self.engine.connect() as connection:
            row = connection.execute(query).one_or_none()
        return self._claim(row) if row is not None else None

    def decide_mid_selfie_claim(
        self,
        claim_id: str,
        *,
        status: MidSelfieStatus,
        decided_by: DecidedBy,
        decided_at: datetime,
        only_if_status: Sequence[str] | None = None,
    ) -> MidSelfieClaim | None:
        check_claim_fields(status, "skipped", decided_by, decided_at)
        where = [mid_selfie_claim.c.id == claim_id]
        if only_if_status is not None:
            # In the UPDATE itself, so a decision taken between a caller's read
            # and this write cannot be overwritten.
            where.append(mid_selfie_claim.c.status.in_(tuple(only_if_status)))
        with self._write_engine.begin() as connection:
            changed = connection.execute(
                update(mid_selfie_claim)
                .where(*where)
                .values(status=status, decided_by=decided_by, decided_at=decided_at)
            ).rowcount
            if not changed:
                return None
            row = connection.execute(
                select(mid_selfie_claim).where(mid_selfie_claim.c.id == claim_id)
            ).one()
        return self._claim(row)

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
