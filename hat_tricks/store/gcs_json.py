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
      "claims": [{"id", "steal_id", "victim_person_id", "status",
                  "classifier_verdict", "decided_by", "decided_at",
                  "created_at"}],
      "schedule": null | {"shifts", "version", "updated_by", "updated_at"}
    }

"claims" came later than the rest, so an object written before the mid-selfie
feature has no such key. Every read goes through _claims, which treats a
missing key as an empty list, and the format number stays 1.
"""

import json
import random
import threading
import time
import uuid
from collections.abc import Callable, Sequence
from datetime import UTC, datetime, timedelta
from typing import Any, TypeVar

from google.api_core.exceptions import NotFound, PreconditionFailed

from hat_tricks.hats import is_hat_id
from hat_tricks.score import Steal
from hat_tricks.store.types import (
    NAME_MAX,
    ClassifierVerdict,
    ConcurrentWrite,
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

DEFAULT_OBJECT = "hat-tricks.json"
FORMAT = 1
MAX_RETRIES = 5
# The first retry waits about this long; each later one waits twice as long.
BACKOFF_SECONDS = 0.05

T = TypeVar("T")
Data = dict[str, Any]


def _empty() -> Data:
    return {"format": FORMAT, "people": [], "steals": [], "claims": [], "schedule": None}


def _claims(data: Data) -> list[Data]:
    """The claim rows, added to the data when the object predates them."""
    claims = data.get("claims")
    if not isinstance(claims, list):
        claims = []
        data["claims"] = claims
    return claims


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
        return json.loads(raw), int(blob.generation)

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
        if stamps:
            latest = max(_from_text(stamp) for stamp in stamps)
            if now <= latest:
                now = latest + timedelta(microseconds=1)
        return now

    @staticmethod
    def _log_rows(data: Data) -> list[tuple[StealLogRow, datetime]]:
        """Every steal whose person exists, with its created_at, unsorted."""
        people = {row["id"]: row["name"] for row in data["people"]}
        rows: list[tuple[StealLogRow, datetime]] = []
        for steal in data["steals"]:
            hat_id = steal["hat_id"]
            thief = people.get(steal["person_id"])
            if thief is None or not is_hat_id(hat_id):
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

    def merge_people(self, from_id: str, into_id: str) -> None:
        if from_id == into_id:
            raise ValueError("a person cannot be merged into itself")

        def change(data: Data) -> tuple[None, bool]:
            ids = {row["id"] for row in data["people"]}
            for person_id in (from_id, into_id):
                if person_id not in ids:
                    raise ValueError(f"no person with id {person_id!r}")
            # Both edits are made to the copy this attempt downloaded, and the
            # whole copy goes up in one conditional upload.
            for steal in data["steals"]:
                if steal["person_id"] == from_id:
                    steal["person_id"] = into_id
            for claim in _claims(data):
                if claim["victim_person_id"] == from_id:
                    claim["victim_person_id"] = into_id
            data["people"] = [row for row in data["people"] if row["id"] != from_id]
            return None, True

        try:
            self._write(change)
        except PreconditionFailed as error:
            # The retries are used up and no version of the object was ever
            # written, so the admin can be told to try the merge again.
            raise ConcurrentWrite("the merge lost every attempt to another write") from error

    def record_steal(self, steal: Steal, recorded_by: str, photo_id: str | None = None) -> str:
        if steal.stolen_at.tzinfo is None:
            raise ValueError("stolen_at must be timezone-aware")
        if not is_hat_id(steal.hat_id):
            raise ValueError(f"not a hat id: {steal.hat_id!r}")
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
                    data["claims"] = [
                        claim for claim in _claims(data) if claim["steal_id"] != steal_id
                    ]
                    return (found[0] if found else None), True
            return None, False

        return self._write(change)

    def previous_steal(self, steal_id: str) -> PreviousSteal | None:
        rows = sorted(
            self._log_rows(self._read()),
            key=lambda pair: (pair[0].stolen_at, pair[1], pair[0].id),
        )
        index = next((at for at, pair in enumerate(rows) if pair[0].id == steal_id), None)
        if index is None:
            return None
        hat_id = rows[index][0].hat_id
        for row, created_at in reversed(rows[:index]):
            if row.hat_id != hat_id:
                continue
            return PreviousSteal(
                id=row.id,
                person_id=row.person_id,
                hat_id=row.hat_id,
                stolen_at=row.stolen_at,
                created_at=created_at,
                photo_id=row.photo_id,
            )
        return None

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
        decided = _to_text(decided_at)

        def change(data: Data) -> tuple[str, bool]:
            if not any(row["id"] == steal_id for row in data["steals"]):
                raise ValueError(f"no steal with id {steal_id!r}")
            if any(row["steal_id"] == steal_id for row in _claims(data)):
                raise ValueError(f"steal {steal_id!r} already has a mid-selfie claim")
            if victim_person_id is not None and not any(
                row["id"] == victim_person_id for row in data["people"]
            ):
                raise ValueError(f"no person with id {victim_person_id!r}")
            _claims(data).append(
                {
                    "id": claim_id,
                    "steal_id": steal_id,
                    "victim_person_id": victim_person_id,
                    "status": status,
                    "classifier_verdict": classifier_verdict,
                    "decided_by": decided_by,
                    "decided_at": decided,
                    "created_at": _to_text(self._next_created_at(data)),
                }
            )
            return claim_id, True

        return self._write(change)

    @staticmethod
    def _claim(row: Data) -> MidSelfieClaim:
        return MidSelfieClaim(
            id=row["id"],
            steal_id=row["steal_id"],
            victim_person_id=row["victim_person_id"],
            status=row["status"],
            classifier_verdict=row["classifier_verdict"],
            decided_by=row["decided_by"],
            decided_at=_from_text(row["decided_at"]),
        )

    def list_mid_selfie_claims(self) -> list[MidSelfieClaim]:
        claims = [self._claim(row) for row in _claims(self._read())]
        return sorted(claims, key=lambda claim: (claim.decided_at, claim.id))

    def get_mid_selfie_claim(self, claim_id: str) -> MidSelfieClaim | None:
        for row in _claims(self._read()):
            if row["id"] == claim_id:
                return self._claim(row)
        return None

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
        decided = _to_text(decided_at)

        def change(data: Data) -> tuple[MidSelfieClaim | None, bool]:
            for row in _claims(data):
                if row["id"] != claim_id:
                    continue
                # Inside the read-modify-write, so a decision taken between a
                # caller's read and this write cannot be overwritten.
                if only_if_status is not None and row["status"] not in only_if_status:
                    return None, False
                row["status"] = status
                row["decided_by"] = decided_by
                row["decided_at"] = decided
                return self._claim(row), True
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
