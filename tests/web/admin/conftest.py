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


@pytest.fixture
def closed_client(settings, store, photos, clock):
    """A client of an app with HAT_TRICKS_ADMIN_TOKEN unset."""
    return app_with(settings, store, photos, clock, admin_token=None).test_client()


@pytest.fixture
def rotated_client(settings, store, photos, clock):
    """A client holding a session for "secret" on an app whose token changed."""
    app = app_with(settings, store, photos, clock, admin_token="rotated")
    client = app.test_client()
    with client.session_transaction() as session:
        session["admin"] = session_cookie_for("secret")
    return client
