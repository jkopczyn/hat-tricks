"""The self-report form: one steal, with a photo, reported by whoever saw it.

Off-shift reports are accepted and recorded. The rules punish them by
reversal, which the admin does by deleting the steal.
"""

from dataclasses import dataclass
from typing import Any

from flask import Blueprint, Response, flash, make_response, redirect, render_template, request

from hat_tricks.hats import HAT_IDS, HatId, hat_by_id, is_hat_id
from hat_tricks.score import Steal
from hat_tricks.store.types import NAME_MAX, normalize_name
from hat_tricks.web.imaging import UnreadablePhoto, process_photo
from hat_tricks.web.support import ext, on_shift_now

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


def _form_page(entered: Entered, error: str | None = None, status: int = 200) -> Response:
    on_shift = on_shift_now(ext().clock())
    html = render_template(
        "report.html",
        choices=_hat_choices(on_shift),
        entered=entered,
        error=error,
        name_max=NAME_MAX,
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
        hat_tricks.store.record_steal(
            Steal(hat_id=hat.id, user_id=person.id, stolen_at=hat_tricks.clock()),
            recorded_by=recorded_by,
            photo_id=photo_id,
        )
    except Exception:
        # Nothing points at the photo, so it would be stored for nobody.
        hat_tricks.photos.delete(photo_id)
        raise

    flash(f"Thanks. {person.name} stole the {hat.name}.")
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
