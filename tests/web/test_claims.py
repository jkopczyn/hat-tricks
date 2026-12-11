"""The victim's yes-or-no answer at /claims/<id>/answer."""

from hat_tricks.web.claims import CLAIM_GONE, CONFIRMED, REJECTED
from hat_tricks.web.support import NAME_COOKIE
from tests.web.test_public import claim_against


def flashes(client):
    with client.session_transaction() as session:
        return [message for _category, message in session.get("_flashes", [])]


def answer(client, claim_id, value="yes"):
    return client.post(f"/claims/{claim_id}/answer", data={"answer": value})


def as_victim(client, name="Grace"):
    client.set_cookie(NAME_COOKIE, name, domain="localhost")
    return client


def test_yes_confirms_the_claim(client, store, clock):
    claim_id, _victim, _thief = claim_against(store)

    response = answer(as_victim(client), claim_id)

    assert response.status_code == 303
    assert response.headers["Location"] == "/"
    claim = store.get_mid_selfie_claim(claim_id)
    assert claim.status == "confirmed"
    assert claim.decided_by == "victim"
    assert claim.decided_at == clock.now
    assert flashes(client) == [CONFIRMED]


def test_no_rejects_the_claim(client, store):
    claim_id, _victim, _thief = claim_against(store)

    answer(as_victim(client), claim_id, "no")

    assert store.get_mid_selfie_claim(claim_id).status == "rejected"
    assert flashes(client) == [REJECTED]


def test_the_victim_can_answer_a_provisional_claim(client, store):
    claim_id, _victim, _thief = claim_against(store, status="provisional")

    answer(as_victim(client), claim_id, "no")

    assert store.get_mid_selfie_claim(claim_id).status == "rejected"


def test_nobody_else_can_answer(client, store):
    claim_id, _victim, _thief = claim_against(store)

    for attempt, client_name in enumerate((None, "Ada", "Nobody"), start=1):
        fresh = client if client_name is None else as_victim(client, client_name)
        response = answer(fresh, claim_id)
        assert response.status_code == 303
        assert store.get_mid_selfie_claim(claim_id).status == "pending"
        # The flashes of the earlier attempts are still in the session.
        assert flashes(client) == [CLAIM_GONE] * attempt


def test_a_settled_claim_cannot_be_answered_again(client, store):
    claim_id, _victim, _thief = claim_against(store, status="confirmed")

    answer(as_victim(client), claim_id, "no")

    assert store.get_mid_selfie_claim(claim_id).status == "confirmed"
    assert flashes(client) == [CLAIM_GONE]


def test_an_unknown_claim_and_an_unknown_answer_change_nothing(client, store):
    claim_id, _victim, _thief = claim_against(store)
    victim = as_victim(client)

    assert answer(victim, "not-a-claim").status_code == 303
    assert answer(victim, claim_id, "maybe").status_code == 303
    assert answer(victim, claim_id, "").status_code == 303

    assert store.get_mid_selfie_claim(claim_id).status == "pending"
    assert flashes(client) == [CLAIM_GONE, CLAIM_GONE, CLAIM_GONE]
