"""What the app needs from wherever steals, people and the schedule are kept.

Two modules implement HatStore: store/sql.py for SQLite and Postgres, through
SQLAlchemy Core, and store/gcs_json.py for one JSON object in a GCS bucket.
The tests also run against the in-memory fake in tests/fakes.py.
"""

import re
from dataclasses import dataclass
from datetime import datetime
from typing import NamedTuple, Protocol

from hat_tricks.hats import HatId
from hat_tricks.score import Steal

NAME_MAX = 60  # longest accepted thief or reporter name, after normalize_name

_WHITESPACE = re.compile(r"\s+")


class ConcurrentWrite(Exception):
    """Another write kept this one from completing, and nothing was changed.

    Raised by stores that write by read-modify-upload once the retries are
    used up. The caller can offer the same operation again.
    """


@dataclass(frozen=True)
class Person:
    id: str  # str(uuid4())
    name: str  # display name: the first spelling seen, after normalize_name


@dataclass(frozen=True)
class StealLogRow:
    id: str  # str(uuid4())
    hat_id: HatId
    person_id: str
    thief: str  # the person's stored name (not public_name)
    stolen_at: datetime
    recorded_by: str | None  # "admin", or the reporter's name
    photo_id: str | None


@dataclass(frozen=True)
class StoredSchedule:
    raw: str | None
    version: int  # 0 when nothing has been saved, and always 0 for an override


class LoadedSteals(NamedTuple):
    steals: list[Steal]  # oldest first: stolen_at, then created_at, then id
    names: dict[str, str]  # person id -> public_name


def public_name(name: str | None) -> str:
    """A thief's public name: the stored name, or a placeholder when blank."""
    stripped = name.strip() if name is not None else ""
    return stripped if stripped else "Someone"


def normalize_name(name: str) -> str:
    """Strip, and collapse every run of whitespace to one space."""
    return _WHITESPACE.sub(" ", name.strip())


def name_key(name: str) -> str:
    """The find-or-create key for a name."""
    return normalize_name(name).casefold()


class HatStore(Protocol):
    def load_steals(self) -> LoadedSteals:
        """Every recorded theft, oldest first, with the thieves' public names."""
        ...

    def list_steal_log(self) -> list[StealLogRow]:
        """Every recorded theft, newest first: stolen_at, created_at, then id."""
        ...

    def list_people(self) -> list[Person]:
        """Every person, sorted by name.casefold(); for the admin datalist."""
        ...

    def find_or_create_person(self, name: str) -> Person:
        """The person with this name key, created with normalize_name if absent.

        Raises ValueError when the normalized name is empty or longer than
        NAME_MAX. Two concurrent calls with the same key return the same person.
        """
        ...

    def merge_people(self, from_id: str, into_id: str) -> None:
        """Move every steal of from_id to into_id and delete the from_id row.

        into_id keeps its display name. Raises ValueError when the two ids are
        the same or when either person does not exist, and in both cases
        changes nothing. The whole move is one atomic write, so a reader never
        sees the steals reassigned without the row removed, or the other way
        round.

        The merged-away name key is freed, so a later report of that spelling
        creates a new person.

        Raises ConcurrentWrite, having changed nothing, when other writes keep
        the merge from completing.
        """
        ...

    def record_steal(self, steal: Steal, recorded_by: str, photo_id: str | None = None) -> str:
        """Record a theft and return the new steal id."""
        ...

    def delete_steal(self, steal_id: str) -> StealLogRow | None:
        """Delete a theft and return the deleted row, or None if there was none."""
        ...

    def load_schedule(self) -> StoredSchedule:
        """The stored schedule JSON, with version 0 when none has been saved."""
        ...

    def save_schedule(self, json_text: str, expected_version: int, updated_by: str) -> bool:
        """Write the schedule, unless the version moved or an override is set.

        Returns False, and writes nothing, when the stored version is not
        expected_version or a schedule override is set. Success sets the
        version to expected_version + 1.
        """
        ...
