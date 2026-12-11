"""The admin sign-in page, the session it writes, and the gate on every route.

The token comparison itself is tested in tests/web/test_auth.py.
"""

from tests.web.admin.conftest import SIGN_IN, schedule_form, session_cookie_for, text
from tests.web.conftest import ADMIN_TOKEN

CLOSED = "The admin tool is closed: HAT_TRICKS_ADMIN_TOKEN is not set."
WRONG = "That's not the admin token."


class TestSignInPage:
    def test_sign_in_page_says_closed_when_no_token_is_set(self, closed_client):
        response = closed_client.get(SIGN_IN)
        assert response.status_code == 200
        assert CLOSED in text(response)
        assert 'name="token"' not in text(response)

    def test_sign_in_post_is_refused_when_no_token_is_set(self, closed_client):
        response = closed_client.post(SIGN_IN, data={"token": ""})
        assert response.status_code == 403
        assert CLOSED in text(response)
        with closed_client.session_transaction() as session:
            assert "admin" not in session

    def test_wrong_token_shows_an_error(self, client):
        response = client.post(SIGN_IN, data={"token": "guess"})
        assert response.status_code == 400
        assert WRONG in text(response)
        with client.session_transaction() as session:
            assert "admin" not in session

    def test_right_token_signs_in_and_redirects(self, client):
        response = client.post(SIGN_IN, data={"token": ADMIN_TOKEN})
        assert response.status_code == 303
        assert response.headers["Location"] == "/admin"
        with client.session_transaction() as session:
            assert session["admin"] == session_cookie_for(ADMIN_TOKEN)
        assert client.get("/admin").status_code == 200

    def test_changing_the_token_signs_everyone_out(self, rotated_client):
        response = rotated_client.get("/admin")
        assert response.status_code == 302
        assert response.headers["Location"] == SIGN_IN

    def test_sign_out_clears_the_session(self, admin_client):
        response = admin_client.post("/admin/sign-out")
        assert response.status_code == 303
        assert response.headers["Location"] == "/"
        with admin_client.session_transaction() as session:
            assert "admin" not in session
        assert admin_client.get("/admin").headers["Location"] == SIGN_IN


class TestGating:
    def test_admin_redirects_to_sign_in_without_a_session(self, client):
        response = client.get("/admin")
        assert response.status_code == 302
        assert response.headers["Location"] == SIGN_IN

    def test_the_signed_in_page_offers_sign_out(self, admin_client):
        body = text(admin_client.get("/admin"))
        assert 'action="/admin/sign-out"' in body
        assert 'content="noindex, nofollow"' in body

    def test_refuses_every_admin_post_without_a_session(self, client, store):
        posts = [
            ("/admin/steals", {"hat": "wizard", "thief": "Ada"}),
            ("/admin/steals/11111111-1111-4111-8111-111111111111/delete", {}),
            ("/admin/schedule", schedule_form(version=0)),
            (
                "/admin/players/merge",
                {"from_name": "Adaa", "into_name": "Ada", "confirm": "on"},
            ),
        ]
        for path, data in posts:
            response = client.post(path, data=data)
            assert response.status_code == 303, path
            assert response.headers["Location"] == SIGN_IN, path

        assert store.list_steal_log() == []
        assert store.list_people() == []
        assert store.load_schedule().raw is None
        assert "You're not signed in. Reload." in text(client.get(SIGN_IN))
