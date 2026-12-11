"""A HatStore kept as one JSON object in a Google Cloud Storage bucket.

This lets the app run on Cloud Run with no database. Every read downloads the
whole object. Every write downloads it with its generation, changes it, and
uploads it with if_generation_match set to that generation (0 when the object
does not exist yet), so a write that raced another one fails with
PreconditionFailed instead of losing the other write. Such a write is retried
from a fresh download up to MAX_RETRIES times.

The client is created on first use, as in hat_tricks.photos.gcs, so that
constructing this store needs no credentials.

The object looks like this, with every datetime in ISO 8601 with an offset:

    {
      "format": 1,
      "people": [{"id", "name", "name_key", "created_at"}],
      "steals": [{"id", "hat_id", "person_id", "stolen_at", "recorded_by",
                  "photo_id", "created_at"}],
      "hats": [{"id", "name", "photo_id", "added_by", "added_at"}],
      "bonuses": [{"id", "person_id", "points", "reason", "awarded_at",
                   "recorded_by", "created_at"}],
      "schedule": null | {"shifts", "version", "updated_by", "updated_at"}
    }

"hats" holds only the hats an admin added; the six built-in ones come first
from hat_tricks.hats. An object written before a key existed is read as
having that key empty, so the format number has not changed.
"""

import json
import random
import threading
import time
import uuid
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any, TypeVar

from google.api_core.exceptions import NotFound, PreconditionFailed

from hat_tricks.score import Steal
from hat_tricks.store.types import (
    NAME_MAX,
    BonusRow,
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

DEFAULT_OBJECT = "hat-tricks.json"
FORMAT = 1
MAX_RETRIES = 5
# The first retry waits about this long; each later one waits twice as long.
BACKOFF_SECONDS = 0.05

T = TypeVar("T")
Data = dict[str, Any]


# The keys whose value is a list of rows. A stored object written before one
# of them existed is read as having it empty.
ROW_KEYS = ("people", "steals", "hats", "bonuses")


def _empty() -> Data:
    return {
        "format": FORMAT,
        "people": [],
        "steals": [],
        "hats": [],
        "bonuses": [],
        "schedule": None,
    }


def _filled(data: Data) -> Data:
    """The data with every key this version expects present."""
    for key in ROW_KEYS:
        data.setdefault(key, [])
    data.setdefault("schedule", None)
    return data


def _to_text(at: datetime) -> str:
    if at.tzinfo is None:
        raise ValueError(f"datetime must be timezone-aware: {at!r}")
    return at.astimezone(UTC).isoformat()


def _from_text(text: str) -> datetime:
    parsed = datetime.fromisoformat(text)
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


class GcsJsonHatStore:
    """A HatStore on one JSON object in a GCS bucket."""

    def __init__(
        self,
        bucket: str,
        object_name: str = DEFAULT_OBJECT,
        *,
        client: Any | None = None,
        schedule_override: str | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.bucket_name = bucket
        self.object_name = object_name
        self._client = client
        self._client_lock = threading.Lock()
        self._schedule_override = schedule_override
        self._sleep = sleep

    def _blob(self) -> Any:
        with self._client_lock:
            if self._client is None:
                from google.cloud import storage

                self._client = storage.Client()
            client = self._client
        return client.bucket(self.bucket_name).blob(self.object_name)

    def _download(self) -> tuple[Data, int]:
        """The stored data and its generation, or empty data and 0 when absent."""
        blob = self._blob()
        try:
            raw = blob.download_as_bytes()
        except NotFound:
            return _empty(), 0
        # The download sets the generation from the response headers, so the
        # data and the generation always belong to the same version.
        return _filled(json.loads(raw)), int(blob.generation)

    def _read(self) -> Data:
        return self._download()[0]

    def _write(self, change: Callable[[Data], tuple[T, bool]]) -> T:
        """Apply change to a fresh copy of the data and upload it if it changed.

        change returns (result, changed). It may run more than once, so it must
        not have effects outside the data it is given.
        """
        for attempt in range(MAX_RETRIES + 1):
            data, generation = self._download()
            result, changed = change(data)
            if not changed:
                return result
            try:
                self._blob().upload_from_string(
                    json.dumps(data, separators=(",", ":")),
                    content_type="application/json",
                    if_generation_match=generation,
                )
            except PreconditionFailed:
                if attempt == MAX_RETRIES:
                    raise
                self._sleep(BACKOFF_SECONDS * 2**attempt * (1 + random.random()))
                continue
            return result
        raise AssertionError("unreachable")

    @staticmethod
    def _next_created_at(data: Data) -> datetime:
        """A creation time later than every one already stored.

        Steals with equal stolen_at are ordered by created_at, so two steals
        recorded in the same microsecond, or by instances whose clocks
        disagree, still keep the order they were written in.
        """
        now = utc_now()
        stamps = [row["created_at"] for row in data["people"]]
        stamps += [row["created_at"] for row in data["steals"]]
        stamps += [row["added_at"] for row in data["hats"]]
        stamps += [row["created_at"] for row in data["bonuses"]]
        if stamps:
            latest = max(_from_text(stamp) for stamp in stamps)
            if now <= latest:
                now = latest + timedelta(microseconds=1)
        return now

    def list_hats(self) -> list[HatRow]:
        return hats_with_builtins(
            [
                HatRow(
                    id=row["id"],
                    name=row["name"],
                    photo_id=row["photo_id"],
                    added_by=row["added_by"],
                    added_at=_from_text(row["added_at"]),
                )
                for row in self._read()["hats"]
            ]
        )

    def add_hat(self, name: str, photo_id: str, added_by: str | None = None) -> HatRow:
        def change(data: Data) -> tuple[HatRow, bool]:
            existing = hats_with_builtins(
                [
                    HatRow(
                        id=row["id"],
                        name=row["name"],
                        photo_id=row["photo_id"],
                        added_by=row["added_by"],
                        added_at=_from_text(row["added_at"]),
                    )
                    for row in data["hats"]
                ]
            )
            normalized, hat_id = new_hat_name_and_id(name, existing)
            added_at = self._next_created_at(data)
            data["hats"].append(
                {
                    "id": hat_id,
                    "name": normalized,
                    "photo_id": photo_id,
                    "added_by": added_by,
                    "added_at": _to_text(added_at),
                }
            )
            return (
                HatRow(
                    id=hat_id,
                    name=normalized,
                    photo_id=photo_id,
                    added_by=added_by,
                    added_at=added_at,
                ),
                True,
            )

        return self._write(change)

    @staticmethod
    def _log_rows(data: Data) -> list[tuple[StealLogRow, datetime]]:
        """Every steal whose person exists, with its created_at, unsorted."""
        people = {row["id"]: row["name"] for row in data["people"]}
        rows: list[tuple[StealLogRow, datetime]] = []
        for steal in data["steals"]:
            hat_id = steal["hat_id"]
            thief = people.get(steal["person_id"])
            if thief is None:
                continue
            rows.append(
                (
                    StealLogRow(
                        id=steal["id"],
                        hat_id=hat_id,
                        person_id=steal["person_id"],
                        thief=thief,
                        stolen_at=_from_text(steal["stolen_at"]),
                        recorded_by=steal["recorded_by"],
                        photo_id=steal["photo_id"],
                    ),
                    _from_text(steal["created_at"]),
                )
            )
        return rows

    def _sorted_rows(self, data: Data) -> list[StealLogRow]:
        """Oldest first: stolen_at, then created_at, then id."""
        rows = sorted(
            self._log_rows(data), key=lambda pair: (pair[0].stolen_at, pair[1], pair[0].id)
        )
        return [row for row, _created_at in rows]

    def load_steals(self) -> LoadedSteals:
        steals: list[Steal] = []
        names: dict[str, str] = {}
        for row in self._sorted_rows(self._read()):
            steals.append(Steal(hat_id=row.hat_id, user_id=row.person_id, stolen_at=row.stolen_at))
            names[row.person_id] = public_name(row.thief)
        return LoadedSteals(steals=steals, names=names)

    def list_steal_log(self) -> list[StealLogRow]:
        return list(reversed(self._sorted_rows(self._read())))

    def list_people(self) -> list[Person]:
        people = [Person(id=row["id"], name=row["name"]) for row in self._read()["people"]]
        return sorted(people, key=lambda found: found.name.casefold())

    def find_or_create_person(self, name: str) -> Person:
        normalized = normalize_name(name)
        if not normalized:
            raise ValueError("a name is required")
        if len(normalized) > NAME_MAX:
            raise ValueError(f"a name may be at most {NAME_MAX} characters")
        key = name_key(name)

        def change(data: Data) -> tuple[Person, bool]:
            for row in data["people"]:
                if row["name_key"] == key:
                    return Person(id=row["id"], name=row["name"]), False
            row = {
                "id": str(uuid.uuid4()),
                "name": normalized,
                "name_key": key,
                "created_at": _to_text(self._next_created_at(data)),
            }
            data["people"].append(row)
            return Person(id=row["id"], name=row["name"]), True

        return self._write(change)

    def record_steal(self, steal: Steal, recorded_by: str, photo_id: str | None = None) -> str:
        if steal.stolen_at.tzinfo is None:
            raise ValueError("stolen_at must be timezone-aware")
        if not steal.hat_id:
            raise ValueError("a hat id is required")
        steal_id = str(uuid.uuid4())
        stolen_at = _to_text(steal.stolen_at)

        def change(data: Data) -> tuple[str, bool]:
            if not any(row["id"] == steal.user_id for row in data["people"]):
                raise ValueError(f"no person with id {steal.user_id!r}")
            data["steals"].append(
                {
                    "id": steal_id,
                    "hat_id": steal.hat_id,
                    "person_id": steal.user_id,
                    "stolen_at": stolen_at,
                    "recorded_by": recorded_by,
                    "photo_id": photo_id,
                    "created_at": _to_text(self._next_created_at(data)),
                }
            )
            return steal_id, True

        return self._write(change)

    def delete_steal(self, steal_id: str) -> StealLogRow | None:
        def change(data: Data) -> tuple[StealLogRow | None, bool]:
            for index, steal in enumerate(data["steals"]):
                if steal["id"] == steal_id:
                    found = [row for row, _ in self._log_rows({**data, "steals": [steal]})]
                    del data["steals"][index]
                    return (found[0] if found else None), True
            return None, False

        return self._write(change)

    @staticmethod
    def _bonus_rows(data: Data) -> list[tuple[BonusRow, datetime]]:
        """Every bonus whose person exists, with its created_at, unsorted."""
        people = {row["id"]: row["name"] for row in data["people"]}
        rows: list[tuple[BonusRow, datetime]] = []
        for bonus in data["bonuses"]:
            person = people.get(bonus["person_id"])
            if person is None:
                continue
            rows.append(
                (
                    BonusRow(
                        id=bonus["id"],
                        person_id=bonus["person_id"],
                        person=person,
                        points=bonus["points"],
                        reason=bonus["reason"],
                        awarded_at=_from_text(bonus["awarded_at"]),
                        recorded_by=bonus["recorded_by"],
                    ),
                    _from_text(bonus["created_at"]),
                )
            )
        return rows

    def list_bonuses(self) -> list[BonusRow]:
        rows = sorted(
            self._bonus_rows(self._read()),
            key=lambda pair: (pair[0].awarded_at, pair[1], pair[0].id),
            reverse=True,
        )
        return [row for row, _created_at in rows]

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
        awarded = _to_text(awarded_at)

        def change(data: Data) -> tuple[str, bool]:
            if not any(row["id"] == person_id for row in data["people"]):
                raise ValueError(f"no person with id {person_id!r}")
            data["bonuses"].append(
                {
                    "id": bonus_id,
                    "person_id": person_id,
                    "points": points,
                    "reason": reason,
                    "awarded_at": awarded,
                    "recorded_by": recorded_by,
                    "created_at": _to_text(self._next_created_at(data)),
                }
            )
            return bonus_id, True

        return self._write(change)

    def delete_bonus(self, bonus_id: str) -> BonusRow | None:
        def change(data: Data) -> tuple[BonusRow | None, bool]:
            for index, bonus in enumerate(data["bonuses"]):
                if bonus["id"] == bonus_id:
                    found = [row for row, _ in self._bonus_rows({**data, "bonuses": [bonus]})]
                    del data["bonuses"][index]
                    return (found[0] if found else None), True
            return None, False

        return self._write(change)

    def load_schedule(self) -> StoredSchedule:
        if self._schedule_override is not None:
            return StoredSchedule(raw=self._schedule_override, version=0)
        schedule = self._read()["schedule"]
        if schedule is None:
            return StoredSchedule(raw=None, version=0)
        return StoredSchedule(raw=schedule["shifts"], version=schedule["version"])

    def save_schedule(self, json_text: str, expected_version: int, updated_by: str) -> bool:
        if self._schedule_override is not None:
            return False

        def change(data: Data) -> tuple[bool, bool]:
            schedule = data["schedule"]
            current = schedule["version"] if schedule is not None else 0
            if current != expected_version:
                return False, False
            data["schedule"] = {
                "shifts": json_text,
                "version": expected_version + 1,
                "updated_by": updated_by,
                "updated_at": _to_text(utc_now()),
            }
            return True, True

        return self._write(change)
