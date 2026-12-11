"""What the app needs from wherever steals, people, hats and the schedule are kept.

Two modules implement HatStore: store/sql.py for SQLite and Postgres, through
SQLAlchemy Core, and store/gcs_json.py for one JSON object in a GCS bucket.
The tests also run against the in-memory fake in tests/fakes.py.
"""

import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import NamedTuple, Protocol

from hat_tricks.hats import HAT_NAME_MAX, HATS, HatCatalog, HatId, hat_for, hat_id_from_name
from hat_tricks.score import Steal

NAME_MAX = 60  # longest accepted thief or reporter name, after normalize_name

_WHITESPACE = re.compile(r"\s+")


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
class HatRow:
    """One hat in play: a built-in one, or one an admin added mid-game."""

    id: HatId
    name: str
    photo_id: str | None  # None for a built-in hat, which has art on disk
    added_by: str | None  # the adder's stored name, when one was given
    added_at: datetime | None  # None for a built-in hat


@dataclass(frozen=True)
class BonusRow:
    """Points awarded outside the scoring rules, such as for adding a hat."""

    id: str  # str(uuid4())
    person_id: str
    person: str  # the person's stored name (not public_name)
    points: int
    reason: str  # shown in the admin log, e.g. "Added the Woven sombrero"
    awarded_at: datetime
    recorded_by: str | None  # "admin", or whoever recorded it


class DuplicateHat(ValueError):
    """A hat already has the id this name would get."""


BUILTIN_HAT_ROWS: tuple[HatRow, ...] = tuple(
    HatRow(id=hat.id, name=hat.name, photo_id=None, added_by=None, added_at=None) for hat in HATS
)


def hats_with_builtins(added: Sequence[HatRow]) -> list[HatRow]:
    """The six built-in hats, then the added ones in the order they are given.

    No backend stores the built-in hats. They are the list the app shipped
    with, so every store starts from them and keeps only what was added.
    """
    return [*BUILTIN_HAT_ROWS, *added]


def new_hat_name_and_id(name: str, existing: Sequence[HatRow]) -> tuple[str, HatId]:
    """The stored name and the id for a new hat, with every refusal add_hat
    promises. Every backend validates a new hat through this.

    A name is a duplicate when its id is taken or when a hat already has that
    name, ignoring case. Two hats with one name would give the pages two
    boards and two cards with the same heading.
    """
    normalized = normalize_name(name)
    if not normalized:
        raise ValueError("a hat name is required")
    if len(normalized) > HAT_NAME_MAX:
        raise ValueError(f"a hat name may be at most {HAT_NAME_MAX} characters")
    hat_id = hat_id_from_name(normalized)
    if not hat_id:
        raise ValueError("a hat name needs a letter or a digit in it")
    if hat_id in {row.id for row in existing}:
        raise DuplicateHat(f"a hat already has the id {hat_id!r}")
    if normalized.casefold() in {row.name.casefold() for row in existing}:
        raise DuplicateHat(f"a hat is already called {normalized!r}")
    return normalized, hat_id


def catalog_from(rows: Sequence[HatRow]) -> HatCatalog:
    """The catalog for a hat list as a store returns it."""
    return HatCatalog(hats=tuple(hat_for(row.id, row.name, row.photo_id) for row in rows))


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
    def list_hats(self) -> list[HatRow]:
        """Every hat in play: the six built-in ones, then the added ones.

        The added ones are oldest first, so the list only ever grows at the
        end and the hat order on the pages stays put.
        """
        ...

    def add_hat(self, name: str, photo_id: str, added_by: str | None = None) -> HatRow:
        """Add a hat with this name and photo, and return its row.

        The id is hat_id_from_name(name). Raises DuplicateHat when a hat
        already has that id, and ValueError when the name is blank, longer
        than HAT_NAME_MAX, or has nothing an id can be built from.
        """
        ...

    def list_bonuses(self) -> list[BonusRow]:
        """Every bonus, newest first: awarded_at, created_at, then id."""
        ...

    def record_bonus(
        self,
        person_id: str,
        points: int,
        reason: str,
        awarded_at: datetime,
        recorded_by: str | None = None,
    ) -> str:
        """Award points to a person and return the new bonus id.

        Raises ValueError when awarded_at is naive or there is no such person.
        """
        ...

    def delete_bonus(self, bonus_id: str) -> BonusRow | None:
        """Delete a bonus and return the deleted row, or None if there was none."""
        ...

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
