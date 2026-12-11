"""The self-report form: one steal, with a photo, reported by whoever saw it.

Off-shift reports are accepted and recorded. The rules punish them by
reversal, which the admin does by deleting the steal.

The form also takes a mid-selfie claim: the thief says the victim was taking a
selfie for their own steal at the time. The claim is checked against the clock
here, then by the classifier, and finally by the victim on the public page.

Each client address may have at most REPORT_LIMIT reports accepted in any
REPORT_WINDOW. The counts are kept in memory, per process.
"""

import threading
from collections import deque
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from flask import (
    Blueprint,
    Response,
    current_app,
    flash,
    make_response,
    redirect,
    render_template,
    request,
)

from hat_tricks.hats import HAT_IDS, Hat, HatId, hat_by_id, is_hat_id
from hat_tricks.score import Steal
from hat_tricks.store.types import (
    NAME_MAX,
    ClassifierVerdict,
    DecidedBy,
    MidSelfieStatus,
    PreviousSteal,
    normalize_name,
)
from hat_tricks.web.imaging import UnreadablePhoto, process_photo
from hat_tricks.web.support import HatTricks, ext, on_shift_now

bp = Blueprint("report", __name__)

PUBLIC_PAGE = "/"
NAME_COOKIE = "hat_tricks_name"
COOKIE_MAX_AGE = 365 * 24 * 60 * 60

PICK_A_HAT = "Pick which hat was stolen."
NAME_THE_THIEF = "Say who stole it."
NAME_TOO_LONG = f"Names can be at most {NAME_MAX} characters."
PHOTO_REQUIRED = "Add a photo of the steal."
PHOTO_TOO_LARGE = "That photo is larger than 10 MB."
PHOTO_UNREADABLE = "That file isn't a photo we can read."
TOO_MANY_REPORTS = "Too many reports from this phone. Wait a few minutes."

# A mid-selfie claim is plausible only when the victim's own report of the same
# hat landed within this long before the thief's.
MID_SELFIE_WINDOW = timedelta(minutes=5)
MID_SELFIE_NOT_QUALIFIED = (
    "Your mid-selfie claim didn't qualify: the previous steal of that hat was "
    "too long ago, so there was no selfie to interrupt."
)
MID_SELFIE_COUNTED = "Mid-selfie claim recorded. It counts for now, and {victim} will be asked."
MID_SELFIE_WAITING = "Mid-selfie claim recorded. It counts once {victim} confirms it."

REPORT_LIMIT = 300
REPORT_WINDOW = timedelta(minutes=10)
LIMIT_KEY = "hat_tricks_report_limit"


class ReportLimit:
    """The times of recent accepted reports, per client address."""

    def __init__(self, limit: int = REPORT_LIMIT, window: timedelta = REPORT_WINDOW) -> None:
        self._limit = limit
        self._window = window
        self._lock = threading.Lock()
        self._accepted: dict[str, deque[datetime]] = {}

    def _prune(self, now: datetime) -> None:
        cutoff = now - self._window
        for client, times in list(self._accepted.items()):
            while times and times[0] <= cutoff:
                times.popleft()
            if not times:
                del self._accepted[client]

    def is_full(self, client: str, now: datetime) -> bool:
        """Whether this client has used up its reports for now."""
        with self._lock:
            self._prune(now)
            return len(self._accepted.get(client, ())) >= self._limit

    def record(self, client: str, now: datetime) -> None:
        """Count one accepted report."""
        with self._lock:
            self._accepted.setdefault(client, deque()).append(now)


def _client_address() -> str:
    # The last X-Forwarded-For entry is the one the proxy in front of the app
    # appended (Cloud Run adds exactly one); earlier entries are client-supplied.
    route = request.access_route
    return route[-1] if route else (request.remote_addr or "")


@dataclass(frozen=True)
class Entered:
    """What the reporter typed, so an error page can give it back."""

    hat: str = ""
    thief: str = ""
    reporter: str = ""


def _hat_choices(on_shift: tuple[HatId, ...]) -> list[dict[str, Any]]:
    """The six hats, the ones on shift now first, each in HAT_IDS order."""
    ordered = [hat_id for hat_id in HAT_IDS if hat_id in on_shift]
    ordered += [hat_id for hat_id in HAT_IDS if hat_id not in on_shift]
    return [{"hat": hat_by_id(hat_id), "on_shift": hat_id in on_shift} for hat_id in ordered]


def _classifier_verdict(
    hat_tricks: HatTricks, previous: PreviousSteal, hat: Hat, thief_photo: bytes
) -> ClassifierVerdict:
    """What the classifier says about the victim's selfie, or "skipped".

    Anything that stops the call from happening or from being read counts as
    skipped: no API key, no photo on the victim's steal, or a failure.
    """
    if hat_tricks.classifier is None or previous.photo_id is None:
        return "skipped"
    try:
        victim_photo = hat_tricks.photos.get(previous.photo_id)
        if victim_photo is None:
            return "skipped"
        answer = hat_tricks.classifier.classify(
            victim_photo=victim_photo, thief_photo=thief_photo, hat_name=hat.name
        )
    except Exception:
        # A claim nobody could check waits for the victim instead.
        current_app.logger.exception("mid-selfie classifier failed")
        return "skipped"
    return answer.verdict


def _record_mid_selfie_claim(
    hat_tricks: HatTricks,
    *,
    steal_id: str,
    person_id: str,
    hat: Hat,
    thief_photo: bytes,
    now: datetime,
) -> None:
    """Judge the mid-selfie claim on this steal, record it, and say what happened.

    The steal itself is already recorded, so nothing here is allowed to raise.
    """
    try:
        previous = hat_tricks.store.previous_steal(steal_id)
        qualifies = (
            previous is not None
            and previous.person_id != person_id
            and previous.created_at >= now - MID_SELFIE_WINDOW
        )
        if previous is None or not qualifies:
            _store_claim(
                hat_tricks,
                steal_id=steal_id,
                victim_person_id=None,
                status="rejected_gate",
                classifier_verdict="skipped",
                decided_by="gate",
                now=now,
            )
            flash(MID_SELFIE_NOT_QUALIFIED)
            return

        verdict = _classifier_verdict(hat_tricks, previous, hat, thief_photo)
        status: MidSelfieStatus = "provisional" if verdict == "yes" else "pending"
        decided_by: DecidedBy = "gate" if verdict == "skipped" else "classifier"
        _store_claim(
            hat_tricks,
            steal_id=steal_id,
            victim_person_id=previous.person_id,
            status=status,
            classifier_verdict=verdict,
            decided_by=decided_by,
            now=now,
        )
        victim = _victim_name(hat_tricks, previous.person_id)
        message = MID_SELFIE_COUNTED if status == "provisional" else MID_SELFIE_WAITING
        flash(message.format(victim=victim))
    except Exception:
        # The steal is recorded and the reporter is owed their confirmation.
        current_app.logger.exception("could not record the mid-selfie claim")


def _store_claim(
    hat_tricks: HatTricks,
    *,
    steal_id: str,
    victim_person_id: str | None,
    status: MidSelfieStatus,
    classifier_verdict: ClassifierVerdict,
    decided_by: DecidedBy,
    now: datetime,
) -> None:
    hat_tricks.store.record_mid_selfie_claim(
        steal_id=steal_id,
        victim_person_id=victim_person_id,
        status=status,
        classifier_verdict=classifier_verdict,
        decided_by=decided_by,
        decided_at=now,
    )


def _victim_name(hat_tricks: HatTricks, person_id: str) -> str:
    found = next(
        (person.name for person in hat_tricks.store.list_people() if person.id == person_id),
        None,
    )
    return found or "the other player"


def _form_page(entered: Entered, error: str | None = None, status: int = 200) -> Response:
    on_shift = on_shift_now(ext().clock())
    html = render_template(
        "report.html",
        choices=_hat_choices(on_shift),
        entered=entered,
        error=error,
        name_max=NAME_MAX,
        pick_a_hat=PICK_A_HAT,
        photo_required=PHOTO_REQUIRED,
    )
    return make_response(html, status)


@bp.get("/report")
def form() -> Response:
    return _form_page(Entered(reporter=request.cookies.get(NAME_COOKIE, "")))


@bp.post("/report")
def submit() -> Response:
    hat_tricks = ext()
    hat_value = request.form.get("hat", "").strip()
    thief_value = request.form.get("thief", "")
    reporter_value = request.form.get("reporter", "")
    entered = Entered(hat=hat_value, thief=thief_value, reporter=reporter_value)

    limit: ReportLimit = current_app.extensions[LIMIT_KEY]
    client = _client_address()
    if limit.is_full(client, hat_tricks.clock()):
        return _form_page(entered, TOO_MANY_REPORTS, 429)

    if not is_hat_id(hat_value):
        return _form_page(entered, PICK_A_HAT, 400)
    hat = hat_by_id(hat_value)

    thief = normalize_name(thief_value)
    if not thief:
        return _form_page(entered, NAME_THE_THIEF, 400)
    reporter = normalize_name(reporter_value)
    if len(thief) > NAME_MAX or len(reporter) > NAME_MAX:
        return _form_page(entered, NAME_TOO_LONG, 400)

    upload = request.files.get("photo")
    data = upload.read() if upload is not None else b""
    if not data:
        return _form_page(entered, PHOTO_REQUIRED, 400)
    if len(data) > hat_tricks.settings.max_photo_bytes:
        return _form_page(entered, PHOTO_TOO_LARGE, 400)
    try:
        jpeg = process_photo(data)
    except UnreadablePhoto:
        return _form_page(entered, PHOTO_UNREADABLE, 400)

    photo_id = hat_tricks.photos.put(jpeg)
    try:
        person = hat_tricks.store.find_or_create_person(thief)
        recorded_by = reporter or person.name
        steal_id = hat_tricks.store.record_steal(
            Steal(hat_id=hat.id, user_id=person.id, stolen_at=hat_tricks.clock()),
            recorded_by=recorded_by,
            photo_id=photo_id,
        )
    except Exception:
        # Nothing points at the photo, so it would be stored for nobody.
        hat_tricks.photos.delete(photo_id)
        raise

    limit.record(client, hat_tricks.clock())
    flash(f"Thanks. {person.name} stole the {hat.name}.")
    if request.form.get("mid_selfie"):
        _record_mid_selfie_claim(
            hat_tricks,
            steal_id=steal_id,
            person_id=person.id,
            hat=hat,
            thief_photo=jpeg,
            now=hat_tricks.clock(),
        )
    response = make_response(redirect(PUBLIC_PAGE, code=303))
    response.set_cookie(
        NAME_COOKIE,
        recorded_by,
        max_age=COOKIE_MAX_AGE,
        samesite="Lax",
        httponly=True,
        secure=hat_tricks.settings.is_production,
    )
    return response


def too_large(error: Exception) -> Response:
    """A body over MAX_CONTENT_LENGTH never reaches the view, so answer it here."""
    return _form_page(Entered(), PHOTO_TOO_LARGE, 413)
