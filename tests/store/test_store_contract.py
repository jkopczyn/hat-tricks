"""The HatStore contract, run against the fake, SQLite, GCS JSON and Postgres.

Ported from port:src/lib/store/file.test.ts, with the cases that the Python
interface changed rewritten as section 7.4 of the plan describes.
"""

import uuid
from datetime import UTC, datetime

import pytest

from hat_tricks.photos.types import new_photo_id
from hat_tricks.score import Steal
from hat_tricks.store.types import NAME_MAX, HatStore, StoredSchedule
from tests.store.conftest import Backend

AT = datetime(2020, 1, 3, 22, 0, tzinfo=UTC)
EARLIER = datetime(2020, 1, 3, 21, 0, tzinfo=UTC)
NAIVE = datetime(2020, 1, 3, 22, 0)


def test_is_empty_when_the_database_is_new(store: HatStore) -> None:
    steals, names = store.load_steals()
    assert steals == []
    assert names == {}
    assert store.list_steal_log() == []
    assert store.list_people() == []
    assert store.load_schedule() == StoredSchedule(raw=None, version=0)


def test_creates_the_file_and_its_directory_on_the_first_write(backend: Backend) -> None:
    if backend.name != "sqlite":
        pytest.skip("the database file path is specific to SQLite")
    assert backend.sqlite_path is not None
    assert not backend.sqlite_path.parent.exists()
    store = backend.make()
    assert store.save_schedule("[]", 0, "admin") is True
    assert backend.sqlite_path.exists()
    assert store.load_schedule() == StoredSchedule(raw="[]", version=1)


def test_records_lists_and_deletes_steals(store: HatStore) -> None:
    ada = store.find_or_create_person("Ada")
    grace = store.find_or_create_person("Grace")
    store.record_steal(Steal(hat_id="wizard", user_id=ada.id, stolen_at=AT), "admin")
    store.record_steal(Steal(hat_id="crown", user_id=grace.id, stolen_at=EARLIER), "admin")

    steals, names = store.load_steals()
    assert [steal.hat_id for steal in steals] == ["crown", "wizard"]
    assert steals[1] == Steal(hat_id="wizard", user_id=ada.id, stolen_at=AT)
    assert names[ada.id] == "Ada"
    assert names[grace.id] == "Grace"

    log = store.list_steal_log()
    assert [row.hat_id for row in log] == ["wizard", "crown"]
    assert log[0].thief == "Ada"
    assert log[0].recorded_by == "admin"
    assert log[0].person_id == ada.id

    store.delete_steal(log[0].id)
    assert [row.id for row in store.list_steal_log()] == [log[1].id]


def test_saves_the_schedule_with_a_version_check(store: HatStore) -> None:
    assert store.save_schedule("[]", 0, "admin") is True
    assert store.load_schedule() == StoredSchedule(raw="[]", version=1)
    assert store.save_schedule("[1]", 0, "admin") is False
    assert store.load_schedule() == StoredSchedule(raw="[]", version=1)
    assert store.save_schedule("[1]", 1, "admin") is True
    assert store.load_schedule().version == 2


def test_uses_the_override_schedule_and_refuses_to_replace_it(backend: Backend) -> None:
    store = backend.make(schedule_override="[]")
    assert store.load_schedule() == StoredSchedule(raw="[]", version=0)
    assert store.save_schedule("[1]", 0, "admin") is False
    assert store.load_schedule() == StoredSchedule(raw="[]", version=0)


def test_refuses_a_first_save_with_a_nonzero_expected_version(store: HatStore) -> None:
    assert store.save_schedule("[]", 1, "admin") is False
    assert store.load_schedule() == StoredSchedule(raw=None, version=0)


def test_records_the_photo_id(store: HatStore) -> None:
    thief = store.find_or_create_person("Ada")
    photo_id = new_photo_id()
    store.record_steal(
        Steal(hat_id="wizard", user_id=thief.id, stolen_at=AT), "Ada", photo_id=photo_id
    )
    store.record_steal(Steal(hat_id="crown", user_id=thief.id, stolen_at=EARLIER), "admin")
    log = store.list_steal_log()
    assert [(row.hat_id, row.photo_id) for row in log] == [
        ("wizard", photo_id),
        ("crown", None),
    ]


def test_delete_returns_the_deleted_row(store: HatStore) -> None:
    thief = store.find_or_create_person("Ada")
    steal_id = store.record_steal(Steal(hat_id="wizard", user_id=thief.id, stolen_at=AT), "admin")
    deleted = store.delete_steal(steal_id)
    assert deleted is not None
    assert deleted.id == steal_id
    assert deleted.hat_id == "wizard"
    assert deleted.thief == "Ada"
    assert store.list_steal_log() == []


def test_delete_of_a_missing_id_returns_none(store: HatStore) -> None:
    assert store.delete_steal(str(uuid.uuid4())) is None


def test_finds_an_existing_person_by_name_key(store: HatStore) -> None:
    first = store.find_or_create_person("Ada Lovelace")
    again = store.find_or_create_person("  ada   LOVELACE ")
    assert again.id == first.id
    assert [person.id for person in store.list_people()] == [first.id]


def test_keeps_the_first_spelling_as_the_display_name(store: HatStore) -> None:
    store.find_or_create_person("  Ada   Lovelace ")
    person = store.find_or_create_person("ADA LOVELACE")
    assert person.name == "Ada Lovelace"


def test_refuses_blank_and_overlong_names(store: HatStore) -> None:
    for name in ("", "   ", "\t\n", "x" * (NAME_MAX + 1)):
        with pytest.raises(ValueError):
            store.find_or_create_person(name)
    assert store.find_or_create_person("x" * NAME_MAX).name == "x" * NAME_MAX


def test_lists_people_sorted_by_name(store: HatStore) -> None:
    for name in ("zoe", "Ada", "bob"):
        store.find_or_create_person(name)
    assert [person.name for person in store.list_people()] == ["Ada", "bob", "zoe"]


def test_merges_one_player_into_another(store: HatStore) -> None:
    away = store.find_or_create_person("Adaa")
    keep = store.find_or_create_person("Ada")
    store.record_steal(Steal(hat_id="wizard", user_id=away.id, stolen_at=EARLIER), "admin")
    store.record_steal(Steal(hat_id="crown", user_id=keep.id, stolen_at=AT), "admin")

    store.merge_people(away.id, keep.id)

    steals, names = store.load_steals()
    assert [steal.user_id for steal in steals] == [keep.id, keep.id]
    assert away.id not in names
    assert names == {keep.id: "Ada"}
    assert [(person.id, person.name) for person in store.list_people()] == [(keep.id, "Ada")]
    log = store.list_steal_log()
    assert {row.person_id for row in log} == {keep.id}
    assert {row.thief for row in log} == {"Ada"}


def test_merges_a_player_who_has_no_steals(store: HatStore) -> None:
    away = store.find_or_create_person("Adaa")
    keep = store.find_or_create_person("Ada")
    store.record_steal(Steal(hat_id="wizard", user_id=keep.id, stolen_at=AT), "admin")

    store.merge_people(away.id, keep.id)

    assert [person.id for person in store.list_people()] == [keep.id]
    assert [row.person_id for row in store.list_steal_log()] == [keep.id]


def test_a_merged_away_spelling_can_be_used_again(store: HatStore) -> None:
    away = store.find_or_create_person("Adaa")
    keep = store.find_or_create_person("Ada")
    store.merge_people(away.id, keep.id)

    again = store.find_or_create_person("Adaa")

    assert again.id != away.id
    assert {person.name for person in store.list_people()} == {"Ada", "Adaa"}


def test_merging_a_player_into_itself_is_refused(store: HatStore) -> None:
    person = store.find_or_create_person("Ada")
    store.record_steal(Steal(hat_id="wizard", user_id=person.id, stolen_at=AT), "admin")

    with pytest.raises(ValueError):
        store.merge_people(person.id, person.id)

    assert [found.id for found in store.list_people()] == [person.id]
    assert len(store.list_steal_log()) == 1


def test_merging_an_unknown_id_raises(store: HatStore) -> None:
    person = store.find_or_create_person("Ada")
    store.record_steal(Steal(hat_id="wizard", user_id=person.id, stolen_at=AT), "admin")
    missing = str(uuid.uuid4())

    for from_id, into_id in ((missing, person.id), (person.id, missing)):
        with pytest.raises(ValueError):
            store.merge_people(from_id, into_id)

    assert [found.id for found in store.list_people()] == [person.id]
    assert [row.person_id for row in store.list_steal_log()] == [person.id]


def test_returns_aware_utc_datetimes(store: HatStore) -> None:
    thief = store.find_or_create_person("Ada")
    store.record_steal(Steal(hat_id="wizard", user_id=thief.id, stolen_at=AT), "admin")
    row = store.list_steal_log()[0]
    assert row.stolen_at.tzinfo is not None
    assert row.stolen_at.utcoffset().total_seconds() == 0
    assert row.stolen_at == AT
    steal = store.load_steals().steals[0]
    assert steal.stolen_at.tzinfo is not None
    assert steal.stolen_at == AT


def test_previous_steal_is_none_for_the_first_steal_of_a_hat(store: HatStore) -> None:
    thief = store.find_or_create_person("Ada")
    steal_id = store.record_steal(
        Steal(hat_id="wizard", user_id=thief.id, stolen_at=EARLIER), "admin"
    )
    assert store.previous_steal(steal_id) is None
    assert store.previous_steal(str(uuid.uuid4())) is None


def test_previous_steal_is_the_last_steal_of_the_same_hat(store: HatStore) -> None:
    ada = store.find_or_create_person("Ada")
    grace = store.find_or_create_person("Grace")
    photo_id = new_photo_id()
    first = store.record_steal(
        Steal(hat_id="wizard", user_id=ada.id, stolen_at=EARLIER), "Ada", photo_id=photo_id
    )
    store.record_steal(Steal(hat_id="crown", user_id=grace.id, stolen_at=EARLIER), "admin")
    second = store.record_steal(Steal(hat_id="wizard", user_id=grace.id, stolen_at=AT), "Grace")

    previous = store.previous_steal(second)

    assert previous is not None
    assert previous.id == first
    assert previous.person_id == ada.id
    assert previous.hat_id == "wizard"
    assert previous.stolen_at == EARLIER
    assert previous.photo_id == photo_id
    assert previous.created_at.tzinfo is not None
    assert previous.created_at.utcoffset().total_seconds() == 0


def test_previous_steal_breaks_an_equal_stolen_at_by_creation(store: HatStore) -> None:
    thief = store.find_or_create_person("Ada")
    first = store.record_steal(Steal(hat_id="wizard", user_id=thief.id, stolen_at=AT), "admin")
    second = store.record_steal(Steal(hat_id="wizard", user_id=thief.id, stolen_at=AT), "admin")

    assert store.previous_steal(first) is None
    found = store.previous_steal(second)
    assert found is not None and found.id == first


def record_claim(store: HatStore, steal_id: str, victim_id: str | None, **fields: object) -> str:
    values: dict[str, object] = {
        "status": "pending",
        "classifier_verdict": "skipped",
        "decided_by": "gate",
        "decided_at": AT,
    }
    values.update(fields)
    return store.record_mid_selfie_claim(
        steal_id=steal_id,
        victim_person_id=victim_id,
        **values,  # type: ignore[arg-type]
    )


def test_records_lists_and_reads_a_mid_selfie_claim(store: HatStore) -> None:
    ada = store.find_or_create_person("Ada")
    grace = store.find_or_create_person("Grace")
    store.record_steal(Steal(hat_id="wizard", user_id=ada.id, stolen_at=EARLIER), "Ada")
    steal_id = store.record_steal(Steal(hat_id="wizard", user_id=grace.id, stolen_at=AT), "Grace")

    claim_id = record_claim(store, steal_id, ada.id, status="provisional", classifier_verdict="yes")

    claim = store.get_mid_selfie_claim(claim_id)
    assert claim is not None
    assert claim.id == claim_id
    assert claim.steal_id == steal_id
    assert claim.victim_person_id == ada.id
    assert claim.status == "provisional"
    assert claim.classifier_verdict == "yes"
    assert claim.decided_by == "gate"
    assert claim.decided_at == AT
    assert claim.decided_at.tzinfo is not None
    assert store.list_mid_selfie_claims() == [claim]
    assert store.get_mid_selfie_claim(str(uuid.uuid4())) is None


def test_records_a_claim_with_no_victim(store: HatStore) -> None:
    ada = store.find_or_create_person("Ada")
    steal_id = store.record_steal(Steal(hat_id="wizard", user_id=ada.id, stolen_at=AT), "Ada")

    claim_id = record_claim(store, steal_id, None, status="rejected_gate")

    claim = store.get_mid_selfie_claim(claim_id)
    assert claim is not None
    assert claim.victim_person_id is None
    assert claim.status == "rejected_gate"


def test_lists_claims_oldest_decision_first(store: HatStore) -> None:
    ada = store.find_or_create_person("Ada")
    first_steal = store.record_steal(
        Steal(hat_id="wizard", user_id=ada.id, stolen_at=EARLIER), "Ada"
    )
    second_steal = store.record_steal(Steal(hat_id="crown", user_id=ada.id, stolen_at=AT), "Ada")
    later = record_claim(store, first_steal, None, decided_at=AT)
    earlier = record_claim(store, second_steal, None, decided_at=EARLIER)

    assert [claim.id for claim in store.list_mid_selfie_claims()] == [earlier, later]


def test_decides_a_claim(store: HatStore) -> None:
    ada = store.find_or_create_person("Ada")
    grace = store.find_or_create_person("Grace")
    store.record_steal(Steal(hat_id="wizard", user_id=ada.id, stolen_at=EARLIER), "Ada")
    steal_id = store.record_steal(Steal(hat_id="wizard", user_id=grace.id, stolen_at=AT), "Grace")
    claim_id = record_claim(store, steal_id, ada.id, classifier_verdict="no")

    decided = store.decide_mid_selfie_claim(
        claim_id, status="confirmed", decided_by="victim", decided_at=AT
    )

    assert decided is not None
    assert decided.status == "confirmed"
    assert decided.decided_by == "victim"
    assert decided.classifier_verdict == "no"
    assert store.get_mid_selfie_claim(claim_id) == decided
    assert (
        store.decide_mid_selfie_claim(
            str(uuid.uuid4()), status="rejected", decided_by="admin", decided_at=AT
        )
        is None
    )


def test_only_if_status_decides_a_claim_that_still_has_one_of_those_statuses(
    store: HatStore,
) -> None:
    ada = store.find_or_create_person("Ada")
    grace = store.find_or_create_person("Grace")
    store.record_steal(Steal(hat_id="wizard", user_id=ada.id, stolen_at=EARLIER), "Ada")
    steal_id = store.record_steal(Steal(hat_id="wizard", user_id=grace.id, stolen_at=AT), "Grace")
    claim_id = record_claim(store, steal_id, ada.id, classifier_verdict="no")

    decided = store.decide_mid_selfie_claim(
        claim_id,
        status="confirmed",
        decided_by="victim",
        decided_at=AT,
        only_if_status=("pending", "provisional"),
    )

    assert decided is not None
    assert decided.status == "confirmed"


def test_only_if_status_leaves_a_claim_whose_status_has_moved_on(store: HatStore) -> None:
    ada = store.find_or_create_person("Ada")
    grace = store.find_or_create_person("Grace")
    store.record_steal(Steal(hat_id="wizard", user_id=ada.id, stolen_at=EARLIER), "Ada")
    steal_id = store.record_steal(Steal(hat_id="wizard", user_id=grace.id, stolen_at=AT), "Grace")
    claim_id = record_claim(store, steal_id, ada.id, classifier_verdict="no")
    store.decide_mid_selfie_claim(claim_id, status="rejected", decided_by="admin", decided_at=AT)

    refused = store.decide_mid_selfie_claim(
        claim_id,
        status="confirmed",
        decided_by="victim",
        decided_at=AT,
        only_if_status=("pending", "provisional"),
    )

    assert refused is None
    held = store.get_mid_selfie_claim(claim_id)
    assert held is not None
    assert held.status == "rejected"
    assert held.decided_by == "admin"


def test_refuses_a_claim_on_an_unknown_steal_or_victim(store: HatStore) -> None:
    ada = store.find_or_create_person("Ada")
    steal_id = store.record_steal(Steal(hat_id="wizard", user_id=ada.id, stolen_at=AT), "Ada")

    with pytest.raises(ValueError):
        record_claim(store, str(uuid.uuid4()), None)
    with pytest.raises(ValueError):
        record_claim(store, steal_id, str(uuid.uuid4()))
    assert store.list_mid_selfie_claims() == []


def test_refuses_a_second_claim_on_one_steal(store: HatStore) -> None:
    ada = store.find_or_create_person("Ada")
    steal_id = store.record_steal(Steal(hat_id="wizard", user_id=ada.id, stolen_at=AT), "Ada")
    claim_id = record_claim(store, steal_id, None)

    with pytest.raises(ValueError):
        record_claim(store, steal_id, None)

    assert [claim.id for claim in store.list_mid_selfie_claims()] == [claim_id]


def test_refuses_a_claim_field_it_does_not_know(store: HatStore) -> None:
    ada = store.find_or_create_person("Ada")
    steal_id = store.record_steal(Steal(hat_id="wizard", user_id=ada.id, stolen_at=AT), "Ada")

    for field, value in (
        ("status", "maybe"),
        ("classifier_verdict", "perhaps"),
        ("decided_by", "nobody"),
        ("decided_at", NAIVE),
    ):
        with pytest.raises(ValueError):
            record_claim(store, steal_id, None, **{field: value})

    claim_id = record_claim(store, steal_id, None)
    with pytest.raises(ValueError):
        store.decide_mid_selfie_claim(claim_id, status="maybe", decided_by="admin", decided_at=AT)  # type: ignore[arg-type]
    claim = store.get_mid_selfie_claim(claim_id)
    assert claim is not None and claim.status == "pending"


def test_deleting_a_steal_deletes_its_claim(store: HatStore) -> None:
    ada = store.find_or_create_person("Ada")
    steal_id = store.record_steal(Steal(hat_id="wizard", user_id=ada.id, stolen_at=AT), "Ada")
    claim_id = record_claim(store, steal_id, None)

    store.delete_steal(steal_id)

    assert store.get_mid_selfie_claim(claim_id) is None
    assert store.list_mid_selfie_claims() == []


def test_merging_a_player_moves_the_claims_against_them(store: HatStore) -> None:
    away = store.find_or_create_person("Adaa")
    keep = store.find_or_create_person("Ada")
    grace = store.find_or_create_person("Grace")
    store.record_steal(Steal(hat_id="wizard", user_id=away.id, stolen_at=EARLIER), "admin")
    steal_id = store.record_steal(Steal(hat_id="wizard", user_id=grace.id, stolen_at=AT), "Grace")
    claim_id = record_claim(store, steal_id, away.id)

    store.merge_people(away.id, keep.id)

    claim = store.get_mid_selfie_claim(claim_id)
    assert claim is not None
    assert claim.victim_person_id == keep.id


def test_orders_equal_stolen_at_by_creation(store: HatStore) -> None:
    thief = store.find_or_create_person("Ada")
    store.record_steal(Steal(hat_id="wizard", user_id=thief.id, stolen_at=AT), "admin")
    store.record_steal(Steal(hat_id="crown", user_id=thief.id, stolen_at=AT), "admin")
    assert [steal.hat_id for steal in store.load_steals().steals] == ["wizard", "crown"]
    assert [row.hat_id for row in store.list_steal_log()] == ["crown", "wizard"]
