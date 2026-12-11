"""The victim's answer to a mid-selfie claim.

The public page shows the question only to the phone whose report cookie names
the victim, and this route accepts an answer from that phone only. Anything
else gets the same message as a claim that is already settled, so the page
never tells a visitor that a claim exists.
"""

from flask import Blueprint, Response, flash, make_response, redirect, request

from hat_tricks.view import MID_SELFIE_UNANSWERED
from hat_tricks.web.support import ext, viewer_person_id

bp = Blueprint("claims", __name__)

PUBLIC_PAGE = "/"

CLAIM_GONE = "That question isn't waiting for an answer any more."
CONFIRMED = "Thanks. The steal counts as a mid-selfie steal."
REJECTED = "Thanks. The mid-selfie claim doesn't count."


@bp.post("/claims/<claim_id>/answer")
def answer(claim_id: str) -> Response:
    hat_tricks = ext()
    claim = hat_tricks.store.get_mid_selfie_claim(claim_id)
    viewer = viewer_person_id()
    answered = request.form.get("answer", "")

    mine = (
        claim is not None
        and viewer is not None
        and claim.victim_person_id == viewer
        and claim.status in MID_SELFIE_UNANSWERED
    )
    if not mine or answered not in ("yes", "no"):
        flash(CLAIM_GONE)
        return make_response(redirect(PUBLIC_PAGE, code=303))

    # The status is checked again in the write. The victim's page is built
    # before they answer, so an admin can settle the claim in between, and the
    # admin's decision is the one that stands.
    decided = hat_tricks.store.decide_mid_selfie_claim(
        claim_id,
        status="confirmed" if answered == "yes" else "rejected",
        decided_by="victim",
        decided_at=hat_tricks.clock(),
        only_if_status=MID_SELFIE_UNANSWERED,
    )
    if decided is None:
        flash(CLAIM_GONE)
        return make_response(redirect(PUBLIC_PAGE, code=303))
    flash(CONFIRMED if answered == "yes" else REJECTED)
    return make_response(redirect(PUBLIC_PAGE, code=303))
