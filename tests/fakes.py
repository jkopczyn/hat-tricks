"""In-memory HatStore and PhotoStore for the tests of every track.

Track C runs its store contract tests against MemoryHatStore as well as the
SQL store, so the fake and the database are held to the same contract.
"""

import threading
import uuid
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, replace
from datetime import datetime
from typing import Any

from google.api_core.exceptions import NotFound, PreconditionFailed

from hat_tricks.classifier import SelfieVerdict
from hat_tricks.photos.types import PhotoStore, is_photo_id, new_photo_id
from hat_tricks.score import Steal
from hat_tricks.store.types import (
    NAME_MAX,
    ClassifierVerdict,
    ConcurrentWrite,
    DecidedBy,
    HatStore,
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


@dataclass
class _Record:
    row: StealLogRow
    created_at: datetime
    seq: int


class MemoryHatStore(HatStore):
    """A HatStore kept in lists, with switches that make operations fail."""

    def __init__(
        self,
        people: Iterable[Person] = (),
        schedule_override: str | None = None,
        clock: Callable[[], datetime] = utc_now,
    ) -> None:
        self._lock = threading.Lock()
        self._people: list[Person] = list(people)
        self._records: list[_Record] = []
        self._claims: list[MidSelfieClaim] = []
        self._seq = 0
        self._schedule_override = schedule_override
        self._schedule_raw: str | None = None
        self._schedule_version = 0
        self._clock = clock
        self.fail_load_schedule = False
        self.fail_find_or_create = False
        self.fail_record_steal = False
        self.fail_merge_people = False

    def _sorted_records(self) -> list[_Record]:
        return sorted(self._records, key=lambda r: (r.row.stolen_at, r.created_at, r.row.id))

    def load_steals(self) -> LoadedSteals:
        with self._lock:
            records = self._sorted_records()
            steals = [
                Steal(
                    hat_id=record.row.hat_id,
                    user_id=record.row.person_id,
                    stolen_at=record.row.stolen_at,
                )
                for record in records
            ]
            names = {person.id: public_name(person.name) for person in self._people}
        return LoadedSteals(steals=steals, names=names)

    def list_steal_log(self) -> list[StealLogRow]:
        with self._lock:
            return [record.row for record in reversed(self._sorted_records())]

    def list_people(self) -> list[Person]:
        with self._lock:
            return sorted(self._people, key=lambda person: person.name.casefold())

    def find_or_create_person(self, name: str) -> Person:
        if self.fail_find_or_create:
            raise RuntimeError("store down")
        normalized = normalize_name(name)
        if not normalized:
            raise ValueError("a name is required")
        if len(normalized) > NAME_MAX:
            raise ValueError(f"a name may be at most {NAME_MAX} characters")
        key = name_key(name)
        with self._lock:
            for person in self._people:
                if name_key(person.name) == key:
                    return person
            person = Person(id=str(uuid.uuid4()), name=normalized)
            self._people.append(person)
            return person

    def merge_people(self, from_id: str, into_id: str) -> None:
        if self.fail_merge_people:
            raise ConcurrentWrite("another write won every attempt")
        if from_id == into_id:
            raise ValueError("a person cannot be merged into itself")
        with self._lock:
            by_id = {person.id: person for person in self._people}
            for person_id in (from_id, into_id):
                if person_id not in by_id:
                    raise ValueError(f"no person with id {person_id!r}")
            keep = by_id[into_id]
            for record in self._records:
                if record.row.person_id == from_id:
                    record.row = replace(record.row, person_id=into_id, thief=keep.name)
            self._claims = [
                replace(claim, victim_person_id=into_id)
                if claim.victim_person_id == from_id
                else claim
                for claim in self._claims
            ]
            self._people = [person for person in self._people if person.id != from_id]

    def record_steal(self, steal: Steal, recorded_by: str, photo_id: str | None = None) -> str:
        if self.fail_record_steal:
            raise RuntimeError("store down")
        if steal.stolen_at.tzinfo is None:
            raise ValueError("stolen_at must be timezone-aware")
        with self._lock:
            thief = next(
                (person.name for person in self._people if person.id == steal.user_id), "Someone"
            )
            self._seq += 1
            row = StealLogRow(
                id=str(uuid.uuid4()),
                hat_id=steal.hat_id,
                person_id=steal.user_id,
                thief=thief,
                stolen_at=steal.stolen_at,
                recorded_by=recorded_by,
                photo_id=photo_id,
            )
            self._records.append(_Record(row=row, created_at=self._clock(), seq=self._seq))
            return row.id

    def delete_steal(self, steal_id: str) -> StealLogRow | None:
        with self._lock:
            for index, record in enumerate(self._records):
                if record.row.id == steal_id:
                    del self._records[index]
                    self._claims = [claim for claim in self._claims if claim.steal_id != steal_id]
                    return record.row
            return None

    def previous_steal(self, steal_id: str) -> PreviousSteal | None:
        with self._lock:
            records = self._sorted_records()
            index = next(
                (at for at, record in enumerate(records) if record.row.id == steal_id), None
            )
            if index is None:
                return None
            hat_id = records[index].row.hat_id
            for record in reversed(records[:index]):
                if record.row.hat_id != hat_id:
                    continue
                return PreviousSteal(
                    id=record.row.id,
                    person_id=record.row.person_id,
                    hat_id=record.row.hat_id,
                    stolen_at=record.row.stolen_at,
                    created_at=record.created_at,
                    photo_id=record.row.photo_id,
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
        with self._lock:
            if not any(record.row.id == steal_id for record in self._records):
                raise ValueError(f"no steal with id {steal_id!r}")
            if any(claim.steal_id == steal_id for claim in self._claims):
                raise ValueError(f"steal {steal_id!r} already has a mid-selfie claim")
            if victim_person_id is not None and not any(
                person.id == victim_person_id for person in self._people
            ):
                raise ValueError(f"no person with id {victim_person_id!r}")
            claim = MidSelfieClaim(
                id=str(uuid.uuid4()),
                steal_id=steal_id,
                victim_person_id=victim_person_id,
                status=status,
                classifier_verdict=classifier_verdict,
                decided_by=decided_by,
                decided_at=decided_at,
            )
            self._claims.append(claim)
            return claim.id

    def list_mid_selfie_claims(self) -> list[MidSelfieClaim]:
        with self._lock:
            return sorted(self._claims, key=lambda claim: (claim.decided_at, claim.id))

    def get_mid_selfie_claim(self, claim_id: str) -> MidSelfieClaim | None:
        with self._lock:
            return next((claim for claim in self._claims if claim.id == claim_id), None)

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
        with self._lock:
            for index, claim in enumerate(self._claims):
                if claim.id != claim_id:
                    continue
                if only_if_status is not None and claim.status not in only_if_status:
                    return None
                decided = replace(
                    claim, status=status, decided_by=decided_by, decided_at=decided_at
                )
                self._claims[index] = decided
                return decided
            return None

    def load_schedule(self) -> StoredSchedule:
        if self.fail_load_schedule:
            raise RuntimeError("network")
        with self._lock:
            if self._schedule_override is not None:
                return StoredSchedule(raw=self._schedule_override, version=0)
            return StoredSchedule(raw=self._schedule_raw, version=self._schedule_version)

    def save_schedule(self, json_text: str, expected_version: int, updated_by: str) -> bool:
        with self._lock:
            if self._schedule_override is not None:
                return False
            if self._schedule_version != expected_version:
                return False
            self._schedule_raw = json_text
            self._schedule_version = expected_version + 1
            return True


class MemoryPhotoStore(PhotoStore):
    """A PhotoStore kept in a dict, exposed as .photos for assertions."""

    def __init__(self) -> None:
        self.photos: dict[str, bytes] = {}
        self._lock = threading.Lock()

    def put(self, jpeg: bytes) -> str:
        photo_id = new_photo_id()
        with self._lock:
            self.photos[photo_id] = jpeg
        return photo_id

    def get(self, photo_id: str) -> bytes | None:
        self._check(photo_id)
        with self._lock:
            return self.photos.get(photo_id)

    def delete(self, photo_id: str) -> None:
        self._check(photo_id)
        with self._lock:
            self.photos.pop(photo_id, None)

    @staticmethod
    def _check(photo_id: str) -> None:
        if not is_photo_id(photo_id):
            raise ValueError(f"not a photo id: {photo_id!r}")


@dataclass
class FakeGcsObject:
    data: bytes
    generation: int
    content_type: str | None


class FakeGcsClient:
    """Enough of google.cloud.storage.Client for the stores that use it.

    Objects are kept in .objects, keyed by (bucket name, object name), and
    shared by every bucket and blob this client hands out. Generations count
    up from 1 across the whole client, as GCS generations only increase.

    before_upload, when set, is called with the blob just before each upload
    checks its precondition, so a test can make another writer get in first.
    """

    def __init__(self) -> None:
        self.objects: dict[tuple[str, str], FakeGcsObject] = {}
        self.uploads = 0
        self.before_upload: Callable[[FakeGcsBlob], None] | None = None
        self._next_generation = 1
        self._lock = threading.Lock()

    def bucket(self, name: str) -> "FakeGcsBucket":
        return FakeGcsBucket(self, name)

    def write(self, bucket: str, name: str, data: bytes, content_type: str | None) -> int:
        """Store an object unconditionally and return its new generation."""
        with self._lock:
            generation = self._next_generation
            self._next_generation += 1
            self.objects[(bucket, name)] = FakeGcsObject(data, generation, content_type)
            return generation


class FakeGcsBucket:
    def __init__(self, client: FakeGcsClient, name: str) -> None:
        self.client = client
        self.name = name

    def blob(self, name: str) -> "FakeGcsBlob":
        return FakeGcsBlob(self, name)


class FakeGcsBlob:
    """A blob handle. Like the real one, generation is None until a download or reload."""

    def __init__(self, bucket: FakeGcsBucket, name: str) -> None:
        self.bucket = bucket
        self.name = name
        self.generation: int | None = None

    def _key(self) -> tuple[str, str]:
        return (self.bucket.name, self.name)

    def _stored(self) -> FakeGcsObject:
        found = self.bucket.client.objects.get(self._key())
        if found is None:
            raise NotFound(f"No such object: {self.bucket.name}/{self.name}")
        return found

    def download_as_bytes(self, **_kwargs: Any) -> bytes:
        stored = self._stored()
        self.generation = stored.generation
        return stored.data

    def reload(self, **_kwargs: Any) -> None:
        self.generation = self._stored().generation

    def upload_from_string(
        self,
        data: bytes | str,
        content_type: str = "text/plain",
        if_generation_match: int | None = None,
        **_kwargs: Any,
    ) -> None:
        client = self.bucket.client
        if client.before_upload is not None:
            client.before_upload(self)
        payload = data.encode("utf-8") if isinstance(data, str) else data
        with client._lock:
            client.uploads += 1
            current = client.objects.get(self._key())
            current_generation = current.generation if current is not None else 0
            if if_generation_match is not None and if_generation_match != current_generation:
                raise PreconditionFailed(
                    f"if_generation_match={if_generation_match} but the object is at "
                    f"generation {current_generation}"
                )
            generation = client._next_generation
            client._next_generation += 1
            client.objects[self._key()] = FakeGcsObject(payload, generation, content_type)
        self.generation = generation


class FakeSelfieClassifier:
    """A SelfieClassifier that answers whatever the test set.

    .calls records every request, and .error, when set, is raised instead of
    answering.
    """

    def __init__(self, verdict: str = "yes", reason: str = "a hand is on the hat") -> None:
        self.verdict = verdict
        self.reason = reason
        self.error: Exception | None = None
        self.calls: list[dict[str, Any]] = []

    def classify(
        self, *, victim_photo: bytes, thief_photo: bytes | None, hat_name: str
    ) -> SelfieVerdict:
        self.calls.append(
            {"victim_photo": victim_photo, "thief_photo": thief_photo, "hat_name": hat_name}
        )
        if self.error is not None:
            raise self.error
        return SelfieVerdict(verdict=self.verdict, reason=self.reason)  # type: ignore[arg-type]
