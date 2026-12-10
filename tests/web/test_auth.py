"""The admin sign-in helper. Ported from port:src/lib/admin-auth.test.ts."""

import hashlib
from dataclasses import replace

from flask import session

from hat_tricks.web import create_app
from hat_tricks.web.auth import SESSION_KEY, is_admin, sign_in, sign_out, token_matches


class TestTokenMatches:
    def test_accepts_only_the_exact_configured_token(self):
        assert token_matches("secret", "secret") is True
        assert token_matches("secret ", "secret") is False
        assert token_matches("Secret", "secret") is False
        assert token_matches("secre", "secret") is False

    def test_refuses_everything_when_no_token_is_configured(self):
        assert token_matches("", "") is False
        assert token_matches(None, "secret") is False
        assert token_matches("secret", None) is False


class TestIsAdmin:
    def test_is_admin_accepts_a_session_signed_in_with_the_current_token(self, app):
        with app.test_request_context("/admin"):
            sign_in("secret")
            assert is_admin() is True

    def test_is_admin_refuses_a_session_hash_of_an_old_token(self, app):
        with app.test_request_context("/admin"):
            session[SESSION_KEY] = hashlib.sha256(b"old-token").hexdigest()
            assert is_admin() is False

    def test_is_admin_refuses_a_session_without_a_sign_in(self, app):
        with app.test_request_context("/admin"):
            assert is_admin() is False

    def test_is_admin_refuses_everyone_when_no_token_is_set(self, settings, store, photos):
        app = create_app(replace(settings, admin_token=None), store=store, photos=photos)
        with app.test_request_context("/admin"):
            sign_in("secret")
            assert is_admin() is False

    def test_sign_out_clears_the_session_key(self, app):
        with app.test_request_context("/admin"):
            sign_in("secret")
            sign_out()
            assert SESSION_KEY not in session
            assert is_admin() is False
