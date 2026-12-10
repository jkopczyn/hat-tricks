"""Fixtures for the admin tests, on top of the ones in tests/web/conftest.py."""

import hashlib
import html
from dataclasses import replace

import pytest

from hat_tricks.web import create_app

SIGN_IN = "/admin/sign-in"


def text(response) -> str:
    """The response body with HTML entities turned back into characters.

    The messages ported from the TypeScript app have apostrophes in them, which
    Jinja escapes.
    """
    return html.unescape(response.get_data(as_text=True))


def session_cookie_for(token: str) -> str:
    """What the session holds after signing in with this token."""
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def app_with(settings, store, photos, clock, **changes):
    """The app with some settings changed, for the closed and override tests."""
    app = create_app(replace(settings, **changes), store=store, photos=photos, clock=clock)
    app.config["TESTING"] = True
    return app


def signed_in_client(app, token: str = "secret"):
    """A client of this app with a session for the token."""
    client = app.test_client()
    with client.session_transaction() as session:
        session["admin"] = session_cookie_for(token)
    return client


@pytest.fixture
def closed_client(settings, store, photos, clock):
    """A client of an app with HAT_TRICKS_ADMIN_TOKEN unset."""
    return app_with(settings, store, photos, clock, admin_token=None).test_client()


@pytest.fixture
def rotated_client(settings, store, photos, clock):
    """A client holding a session for "secret" on an app whose token changed."""
    return signed_in_client(app_with(settings, store, photos, clock, admin_token="rotated"))


def editor_row(start: str, hats: tuple[str, ...] = (), no_hats: bool = False) -> dict:
    return {"start": start, "hats": hats, "no_hats": no_hats}


def schedule_form(rows=(), end: str = "", version: int | str = 0, op: str = "save") -> dict:
    """The fields the schedule editor's form posts."""
    fields: dict[str, object] = {"version": str(version), "end": end, "op": op}
    for index, row in enumerate(rows):
        fields[f"row-{index}-start"] = row["start"]
        fields[f"row-{index}-hats"] = list(row["hats"])
        if row["no_hats"]:
            fields[f"row-{index}-no-hats"] = "on"
    return fields
