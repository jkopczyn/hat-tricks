"""The SQLAlchemy Core tables, shared by the SQLite and Postgres backends.

Table and column names match the TypeScript schema in port:src/db/schema.ts,
with two additions the Python app needs: person.name_key for find-or-create,
and hat_steals.photo_id for the self-report photos. The app creates these
tables on a new, empty database and does not migrate the TypeScript app's. It
does make one change to a database it created itself: see _widen_hat_steals in
store/sql.py, which takes the old list of hat ids out of hat_steals.
"""

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import (
    CheckConstraint,
    Column,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    MetaData,
    String,
    Table,
    Text,
    TypeDecorator,
)
from sqlalchemy.engine import Dialect

from hat_tricks.hats import HAT_ID_MAX

PHOTO_ID_LENGTH = 32
UUID_LENGTH = 36
SCHEDULE_ROW_ID = 1


class UtcDateTime(TypeDecorator):
    """A timestamp that is always stored and returned as aware UTC.

    SQLite keeps no offset, so a value read back from it is naive and is read
    as UTC. A naive value on the way in is refused instead of guessed at.
    """

    impl = DateTime(timezone=True)
    cache_ok = True

    def process_bind_param(self, value: Any, dialect: Dialect) -> datetime | None:
        if value is None:
            return None
        if not isinstance(value, datetime):
            raise ValueError(f"not a datetime: {value!r}")
        if value.tzinfo is None:
            raise ValueError(f"datetime must be timezone-aware: {value!r}")
        return value.astimezone(UTC)

    def process_result_value(self, value: Any, dialect: Dialect) -> datetime | None:
        if value is None:
            return None
        if value.tzinfo is None:
            return value.replace(tzinfo=UTC)
        return value.astimezone(UTC)


metadata = MetaData()

person = Table(
    "person",
    metadata,
    Column("id", String(UUID_LENGTH), primary_key=True),
    Column("name", Text, nullable=False),
    Column("name_key", Text, nullable=False, unique=True),
    Column("created_at", UtcDateTime, nullable=False),
)

hat_steals = Table(
    "hat_steals",
    metadata,
    Column("id", String(UUID_LENGTH), primary_key=True),
    Column("hat_id", String(HAT_ID_MAX), nullable=False),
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
    # There is no check constraint on hat_id: the hats are rows in the hats
    # table, which an admin can add to while a game is running, so the set of
    # valid ids is not fixed when the schema is created.
    Index("hat_steals_hat_stolen_at_idx", "hat_id", "stolen_at"),
)

hats = Table(
    "hats",
    metadata,
    # Only the hats an admin added are rows here. The six built-in hats are in
    # hat_tricks.hats, and every store puts them before these.
    Column("id", String(HAT_ID_MAX), primary_key=True),
    Column("name", Text, nullable=False),
    Column("photo_id", String(PHOTO_ID_LENGTH), nullable=False),
    Column("added_by", Text, nullable=True),
    Column("added_at", UtcDateTime, nullable=False),
)

hat_bonuses = Table(
    "hat_bonuses",
    metadata,
    Column("id", String(UUID_LENGTH), primary_key=True),
    Column(
        "person_id",
        String(UUID_LENGTH),
        ForeignKey("person.id", ondelete="CASCADE"),
        nullable=False,
    ),
    Column("points", Integer, nullable=False),
    Column("reason", Text, nullable=False),
    Column("awarded_at", UtcDateTime, nullable=False),
    Column("recorded_by", Text, nullable=True),
    Column("created_at", UtcDateTime, nullable=False),
)

hat_schedule = Table(
    "hat_schedule",
    metadata,
    Column("id", Integer, primary_key=True, autoincrement=False),
    Column("shifts", Text, nullable=False),
    Column("version", Integer, nullable=False),
    Column("updated_by", Text, nullable=True),
    Column("updated_at", UtcDateTime, nullable=False),
    CheckConstraint(f"id = {SCHEDULE_ROW_ID}", name="hat_schedule_single_row"),
)
