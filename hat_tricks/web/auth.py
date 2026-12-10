"""Who may use the admin tool.

A single shared token in HAT_TRICKS_ADMIN_TOKEN, compared in constant time.
With the variable unset the tool is closed to everyone. The session holds a
SHA-256 hash of the token, so changing the token signs everyone out.
"""

import hashlib
import hmac

from flask import session

from hat_tricks.web.support import ext

SESSION_KEY = "admin"
ADMIN_NAME = "admin"
EXPIRED = "You're not signed in. Reload."


def token_matches(given: str | None, expected: str | None) -> bool:
    """True only for the configured token. False when either side is empty."""
    if not given or not expected:
        return False
    return hmac.compare_digest(given.encode("utf-8"), expected.encode("utf-8"))


def _fingerprint(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def sign_in(token: str) -> None:
    """Record that this session holds the current token."""
    session[SESSION_KEY] = _fingerprint(token)
    session.permanent = True


def sign_out() -> None:
    session.pop(SESSION_KEY, None)


def is_admin() -> bool:
    """True when this session signed in with the token that is configured now."""
    expected = ext().settings.admin_token
    if not expected:
        return False
    held = session.get(SESSION_KEY, "")
    if not isinstance(held, str) or not held:
        return False
    return hmac.compare_digest(held, _fingerprint(expected))
