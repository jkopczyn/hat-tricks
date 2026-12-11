"""The mid-selfie claim in the steal log, and the admin's override."""

import pytest

from hat_tricks.score import Steal
from hat_tricks.web.admin import CLAIM_CONFIRMED, CLAIM_GONE, CLAIM_REJECTED
from tests.web.admin.conftest import text
from tests.web.conftest import pacific

CLAIM_ID = "22222222-2222-4222-8222-222222222222"


def claimed_steal(store, status="pending", verdict="skipped"):
    """A steal by Ada with a mid-selfie claim against Grace."""
    victim = store.find_or_create_person("Grace")
    thief = store.find_or_create_person("Ada")
    store.record_steal(
        Steal(hat_id="wizard", user_id=victim.id, stolen_at=pacific("2020-01-01T10:15:00")),
        recorded_by="Grace",
    )
    steal_id = store.record_steal(
        Steal(hat_id="wizard", user_id=thief.id, stolen_at=pacific("2020-01-01T10:20:00")),
        recorded_by="Ada",
    )
    return store.record_mid_selfie_claim(
        steal_id=steal_id,
        victim_person_id=victim.id,
        status=status,
        classifier_verdict=verdict,
        decided_by="gate",
        decided_at=pacific("2020-01-01T10:20:00"),
    )


@pytest.mark.parametrize(
    ("status", "label"),
    [
        ("pending", "Mid-selfie: pending"),
        ("provisional", "Mid-selfie: provisional"),
        ("confirmed", "Mid-selfie: confirmed"),
        ("rejected", "Mid-selfie: rejected"),
        ("rejected_gate", "Mid-selfie: rejected (outside the window)"),
    ],
)
def test_the_log_shows_the_claim_status(admin_client, store, status, label):
    claim_id = claimed_steal(store, status=status)

    body = text(admin_client.get("/admin"))

    assert label in body
    assert f'action="/admin/claims/{claim_id}/decide"' in body
    assert 'value="confirm"' in body
    assert 'value="reject"' in body


def test_a_steal_with_no_claim_says_nothing_about_one(admin_client, store):
    store.record_steal(
        Steal(
            hat_id="wizard",
            user_id=store.find_or_create_person("Ada").id,
            stolen_at=pacific("2020-01-01T10:20:00"),
        ),
        recorded_by="Ada",
    )

    body = text(admin_client.get("/admin"))

    assert "Mid-selfie" not in body


@pytest.mark.parametrize("status", ["pending", "provisional", "rejected", "rejected_gate"])
def test_confirm_overrides_any_status(admin_client, store, clock, status):
    claim_id = claimed_steal(store, status=status)

    response = admin_client.post(f"/admin/claims/{claim_id}/decide", data={"decision": "confirm"})

    assert response.status_code == 303
    assert response.headers["Location"] == "/admin"
    claim = store.get_mid_selfie_claim(claim_id)
    assert claim.status == "confirmed"
    assert claim.decided_by == "admin"
    assert claim.decided_at == clock.now
    assert CLAIM_CONFIRMED in text(admin_client.get("/admin"))


@pytest.mark.parametrize("status", ["pending", "provisional", "confirmed"])
def test_reject_overrides_any_status(admin_client, store, status):
    claim_id = claimed_steal(store, status=status)

    admin_client.post(f"/admin/claims/{claim_id}/decide", data={"decision": "reject"})

    assert store.get_mid_selfie_claim(claim_id).status == "rejected"
    assert CLAIM_REJECTED in text(admin_client.get("/admin"))


def test_an_unknown_claim_or_decision_changes_nothing(admin_client, store):
    claim_id = claimed_steal(store)

    assert (
        admin_client.post(
            f"/admin/claims/{CLAIM_ID}/decide", data={"decision": "confirm"}
        ).status_code
        == 303
    )
    admin_client.post(f"/admin/claims/{claim_id}/decide", data={"decision": "maybe"})
    admin_client.post("/admin/claims/not-a-uuid/decide", data={"decision": "confirm"})

    assert store.get_mid_selfie_claim(claim_id).status == "pending"
    assert CLAIM_GONE in text(admin_client.get("/admin"))


def test_a_signed_out_visitor_cannot_decide_a_claim(client, store):
    claim_id = claimed_steal(store)

    response = client.post(f"/admin/claims/{claim_id}/decide", data={"decision": "confirm"})

    assert response.status_code == 303
    assert response.headers["Location"] == "/admin/sign-in"
    assert store.get_mid_selfie_claim(claim_id).status == "pending"


def test_deleting_the_steal_takes_the_claim_with_it(admin_client, store):
    claim_id = claimed_steal(store)
    steal_id = store.get_mid_selfie_claim(claim_id).steal_id

    admin_client.post(f"/admin/steals/{steal_id}/delete")

    assert store.get_mid_selfie_claim(claim_id) is None
    assert "Mid-selfie" not in text(admin_client.get("/admin"))
