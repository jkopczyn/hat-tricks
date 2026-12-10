"""The admin tool: signing in, recording steals, the steal log, the schedule.

Access is a shared token (see auth.py). A GET without it goes to the sign-in
page; a POST without it writes nothing and says so.
"""

from collections.abc import Callable
from functools import wraps
from typing import Any

from flask import Blueprint, Response, flash, make_response, redirect, render_template, request

from hat_tricks.web.auth import EXPIRED, is_admin, sign_in, sign_out, token_matches
from hat_tricks.web.support import ext

# Full paths, so the index is /admin and not /admin/.
bp = Blueprint("admin", __name__)

ADMIN_PAGE = "/admin"
SIGN_IN_PAGE = "/admin/sign-in"
PUBLIC_PAGE = "/"

CLOSED = "The admin tool is closed: HAT_TRICKS_ADMIN_TOKEN is not set."
WRONG_TOKEN = "That's not the admin token."


def require_admin(view: Callable[..., Response]) -> Callable[..., Response]:
    """Let signed-in requests through; send everyone else to the sign-in page."""

    @wraps(view)
    def guarded(*args: Any, **kwargs: Any) -> Response:
        if is_admin():
            return view(*args, **kwargs)
        if request.method != "GET":
            flash(EXPIRED)
            return make_response(redirect(SIGN_IN_PAGE, code=303))
        return make_response(redirect(SIGN_IN_PAGE))

    return guarded


def _sign_in_page(error: str | None = None, status: int = 200) -> Response:
    token_set = bool(ext().settings.admin_token)
    html = render_template(
        "admin/sign-in.html",
        token_set=token_set,
        closed=CLOSED,
        error=error,
    )
    return make_response(html, status)


@bp.get("/admin/sign-in")
def sign_in_form() -> Response:
    return _sign_in_page()


@bp.post("/admin/sign-in")
def sign_in_submit() -> Response:
    if not ext().settings.admin_token:
        return _sign_in_page(status=403)
    token = request.form.get("token", "")
    if not token_matches(token, ext().settings.admin_token):
        return _sign_in_page(WRONG_TOKEN, 400)
    sign_in(token)
    return make_response(redirect(ADMIN_PAGE, code=303))


@bp.post("/admin/sign-out")
def sign_out_submit() -> Response:
    sign_out()
    return make_response(redirect(PUBLIC_PAGE, code=303))


@bp.get("/admin")
@require_admin
def index() -> Response:
    return make_response(render_template("admin/index.html"))
