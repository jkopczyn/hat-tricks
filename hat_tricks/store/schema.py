"""The SQLAlchemy Core tables, shared by the SQLite and Postgres backends.

Table and column names match the TypeScript schema in port:src/db/schema.ts,
with two additions the Python app needs: person.name_key for find-or-create,
and hat_steals.photo_id for the self-report photos. The app creates these
tables on a new, empty database and does not migrate the TypeScript app's.

mid_selfie_claim came later than the other tables. create_all creates whatever
is missing, so a database made before it gains the table the next time the app
starts, and nothing has to be done by hand.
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

from hat_tricks.hats import HAT_IDS
from hat_tricks.store.types import CLASSIFIER_VERDICTS, DECIDED_BY, MID_SELFIE_STATUSES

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
        name="hat_steals_hat_id_known",
    ),
    Index("hat_steals_hat_stolen_at_idx", "hat_id", "stolen_at"),
)

# One row per mid-selfie claim. The table is created by create_all, so a
# database made before this feature gains it the next time the app starts.
mid_selfie_claim = Table(
    "mid_selfie_claim",
    metadata,
    Column("id", String(UUID_LENGTH), primary_key=True),
    Column(
        "steal_id",
        String(UUID_LENGTH),
        ForeignKey("hat_steals.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
    ),
    Column(
        "victim_person_id",
        String(UUID_LENGTH),
        ForeignKey("person.id", ondelete="SET NULL"),
        nullable=True,
    ),
    Column("status", Text, nullable=False),
    Column("classifier_verdict", Text, nullable=False),
    Column("decided_by", Text, nullable=False),
    Column("decided_at", UtcDateTime, nullable=False),
    Column("created_at", UtcDateTime, nullable=False),
    CheckConstraint(
        "status IN (" + ", ".join(f"'{status}'" for status in MID_SELFIE_STATUSES) + ")",
        name="mid_selfie_claim_status_known",
    ),
    CheckConstraint(
        "classifier_verdict IN ("
        + ", ".join(f"'{verdict}'" for verdict in CLASSIFIER_VERDICTS)
        + ")",
        name="mid_selfie_claim_verdict_known",
    ),
    CheckConstraint(
        "decided_by IN (" + ", ".join(f"'{who}'" for who in DECIDED_BY) + ")",
        name="mid_selfie_claim_decided_by_known",
    ),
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
