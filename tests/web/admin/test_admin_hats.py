"""Adding a hat mid-game, the bonus the adder gets, and deleting a bonus."""

import io

import pytest

from hat_tricks.hats import HAT_IDS, HAT_NAME_MAX
from hat_tricks.score import ADD_HAT_POINTS
from hat_tricks.web.admin import (
    BONUS_GONE,
    BONUS_NOT_RECORDED,
    HAT_EXISTS,
    HAT_NAME_REQUIRED,
    HAT_NAME_TOO_LONG,
    HAT_NAME_UNUSABLE,
    HAT_PHOTO_REQUIRED,
    HAT_PHOTO_TOO_LARGE,
    HAT_PHOTO_UNREADABLE,
)
from tests.web.admin.conftest import SIGN_IN, text

HATS = "/admin/hats"


def post_hat(client, jpeg=None, **fields):
    data = {"name": "Woven sombrero"}
    data.update(fields)
    data = {key: value for key, value in data.items() if value is not None}
    if jpeg is not None:
        data["photo"] = (io.BytesIO(jpeg), "hat.jpg")
    return client.post(HATS, data=data, content_type="multipart/form-data")


def photo(jpeg_bytes):
    return jpeg_bytes(size=(60, 40))


class TestAddHat:
    def test_adds_the_hat_and_stores_its_photo(self, admin_client, store, photos, jpeg_bytes):
        response = post_hat(admin_client, jpeg=photo(jpeg_bytes))

        assert response.status_code == 303
        assert response.headers["Location"] == "/admin"
        added = store.list_hats()[-1]
        assert added.id == "woven-sombrero"
        assert added.name == "Woven sombrero"
        assert added.added_by is None
        assert added.photo_id in photos.photos
        assert len(photos.photos) == 1
        assert "Added the Woven sombrero." in text(admin_client.get("/admin"))

    def test_gives_the_adder_the_bonus(self, admin_client, store, clock, jpeg_bytes):
        post_hat(admin_client, added_by="  ada   LOVELACE ", jpeg=photo(jpeg_bytes))

        assert store.list_hats()[-1].added_by == "ada LOVELACE"
        (bonus,) = store.list_bonuses()
        assert bonus.points == ADD_HAT_POINTS
        assert bonus.reason == "Added the Woven sombrero"
        assert bonus.person == "ada LOVELACE"
        assert bonus.awarded_at == clock.now
        assert bonus.recorded_by == "admin"
        assert [person.name for person in store.list_people()] == ["ada LOVELACE"]
        body = text(admin_client.get("/admin"))
        assert f"ada LOVELACE gets {ADD_HAT_POINTS} points for adding it." in body

    def test_gives_nobody_a_bonus_when_the_adder_is_blank(self, admin_client, store, jpeg_bytes):
        post_hat(admin_client, added_by="   ", jpeg=photo(jpeg_bytes))

        assert len(store.list_hats()) == len(HAT_IDS) + 1
        assert store.list_bonuses() == []
        assert store.list_people() == []

    def test_offers_the_new_hat_on_the_record_form(self, admin_client, jpeg_bytes):
        post_hat(admin_client, jpeg=photo(jpeg_bytes))

        body = text(admin_client.get("/admin"))
        assert 'value="woven-sombrero"' in body

    def test_refuses_a_name_a_hat_already_has(self, admin_client, store, photos, jpeg_bytes):
        post_hat(admin_client, jpeg=photo(jpeg_bytes))

        response = post_hat(admin_client, name="  woven   SOMBRERO ", jpeg=photo(jpeg_bytes))

        assert response.status_code == 400
        assert HAT_EXISTS in text(response)
        assert len(store.list_hats()) == len(HAT_IDS) + 1
        assert len(photos.photos) == 1

    def test_refuses_a_name_a_builtin_hat_already_has(self, admin_client, store, jpeg_bytes):
        response = post_hat(admin_client, name="Spiked crown", jpeg=photo(jpeg_bytes))

        assert response.status_code == 400
        assert HAT_EXISTS in text(response)
        assert len(store.list_hats()) == len(HAT_IDS)

    def test_refuses_a_hat_with_no_photo(self, admin_client, store):
        response = post_hat(admin_client)

        assert response.status_code == 400
        assert HAT_PHOTO_REQUIRED in text(response)
        assert len(store.list_hats()) == len(HAT_IDS)

    def test_gives_back_what_was_entered_with_the_error(self, admin_client):
        response = post_hat(admin_client, name="Woven sombrero", added_by="Ada")

        body = text(response)
        assert 'value="Woven sombrero"' in body
        assert 'value="Ada"' in body

    def test_refuses_a_blank_and_an_unusable_name(self, admin_client, store, jpeg_bytes):
        blank = post_hat(admin_client, name="  ", jpeg=photo(jpeg_bytes))
        assert blank.status_code == 400
        assert HAT_NAME_REQUIRED in text(blank)

        unusable = post_hat(admin_client, name="!!!", jpeg=photo(jpeg_bytes))
        assert unusable.status_code == 400
        assert HAT_NAME_UNUSABLE in text(unusable)

        long_name = post_hat(admin_client, name="x" * (HAT_NAME_MAX + 1), jpeg=photo(jpeg_bytes))
        assert long_name.status_code == 400
        assert HAT_NAME_TOO_LONG in text(long_name)

        assert len(store.list_hats()) == len(HAT_IDS)

    def test_refuses_a_photo_it_cannot_read(self, admin_client, store, photos):
        response = post_hat(admin_client, jpeg=b"not a photo")

        assert response.status_code == 400
        assert HAT_PHOTO_UNREADABLE in text(response)
        assert len(store.list_hats()) == len(HAT_IDS)
        assert photos.photos == {}

    def test_refuses_a_photo_over_the_limit(self, admin_client, store, settings):
        oversized = b"\xff\xd8\xff" + b"0" * settings.max_photo_bytes

        response = post_hat(admin_client, jpeg=oversized)

        assert response.status_code == 400
        assert HAT_PHOTO_TOO_LARGE in text(response)
        assert len(store.list_hats()) == len(HAT_IDS)

    def test_writes_nothing_without_a_session(self, client, store, jpeg_bytes):
        response = post_hat(client, jpeg=photo(jpeg_bytes))

        assert response.status_code == 303
        assert response.headers["Location"] == SIGN_IN
        assert len(store.list_hats()) == len(HAT_IDS)


class TestAddHatFailures:
    """What is left behind when a write fails part of the way through."""

    def test_keeps_no_photo_when_the_hat_cannot_be_stored(
        self, admin_client, store, photos, jpeg_bytes
    ):
        store.fail_add_hat = True

        with pytest.raises(RuntimeError):
            post_hat(admin_client, jpeg=photo(jpeg_bytes))

        assert photos.photos == {}
        assert len(store.list_hats()) == len(HAT_IDS)

    def test_keeps_the_hat_and_says_so_when_the_bonus_cannot_be_recorded(
        self, admin_client, store, jpeg_bytes
    ):
        store.fail_record_bonus = True

        response = post_hat(admin_client, added_by="Ada", jpeg=photo(jpeg_bytes))

        assert response.status_code == 303
        assert store.list_hats()[-1].id == "woven-sombrero"
        assert store.list_bonuses() == []
        body = text(admin_client.get("/admin"))
        assert "Added the Woven sombrero." in body
        assert BONUS_NOT_RECORDED.format(person="Ada") in body
        assert f"{ADD_HAT_POINTS} points for adding it" not in body


class TestStealsOfAnAddedHat:
    def test_records_a_steal_of_an_added_hat_and_logs_it(self, admin_client, store, jpeg_bytes):
        post_hat(admin_client, jpeg=photo(jpeg_bytes))
        added = store.list_hats()[-1]

        response = admin_client.post("/admin/steals", data={"hat": added.id, "thief": "Thief"})

        assert response.status_code == 303
        (row,) = store.list_steal_log()
        assert row.hat_id == added.id
        body = text(admin_client.get("/admin"))
        assert "Thief stole the Woven sombrero." in body
        assert f"/photos/{added.photo_id}.jpg" in body


class TestBonusLog:
    def test_lists_a_bonus_with_its_reason(self, admin_client, store, jpeg_bytes):
        post_hat(admin_client, added_by="Ada", jpeg=photo(jpeg_bytes))

        body = text(admin_client.get("/admin"))
        assert "Bonuses (1)" in body
        assert "Added the Woven sombrero" in body
        assert f"{ADD_HAT_POINTS} points" in body

    def test_deletes_a_bonus(self, admin_client, store, jpeg_bytes):
        post_hat(admin_client, added_by="Ada", jpeg=photo(jpeg_bytes))
        (bonus,) = store.list_bonuses()

        response = admin_client.post(f"/admin/bonuses/{bonus.id}/delete")

        assert response.status_code == 303
        assert store.list_bonuses() == []
        # The hat stays; only the points go.
        assert store.list_hats()[-1].id == "woven-sombrero"

    def test_says_so_when_the_bonus_is_already_gone(self, admin_client):
        response = admin_client.post("/admin/bonuses/11111111-1111-4111-8111-111111111111/delete")

        assert response.status_code == 303
        assert BONUS_GONE in text(admin_client.get("/admin"))

    def test_ignores_an_id_that_is_not_a_bonus_id(self, admin_client, store):
        response = admin_client.post("/admin/bonuses/..%2fnot-an-id/delete")

        assert response.status_code in (303, 404)
        assert store.list_bonuses() == []
