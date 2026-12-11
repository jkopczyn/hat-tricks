"""The self-report form at /report."""

import io
import re
from datetime import timedelta

import pytest
from markupsafe import escape

from hat_tricks.web.report import (
    NAME_COOKIE,
    NAME_THE_THIEF,
    NAME_TOO_LONG,
    PHOTO_REQUIRED,
    PHOTO_TOO_LARGE,
    PHOTO_UNREADABLE,
    PICK_A_HAT,
    REPORT_LIMIT,
    TOO_MANY_REPORTS,
)
from tests.web.conftest import SOMBRERO_ID, SOMBRERO_NAME


def post_report(client, jpeg=None, **fields):
    data = {"hat": "wizard", "thief": "Ada Lovelace", "reporter": "Grace"}
    data.update(fields)
    data = {key: value for key, value in data.items() if value is not None}
    if jpeg is not None:
        data["photo"] = (io.BytesIO(jpeg), "steal.jpg")
    return client.post("/report", data=data, content_type="multipart/form-data")


def shows(response, message):
    """The message is on the page, escaped the way Jinja writes it."""
    return str(escape(message)) in response.get_data(as_text=True)


def flashes(client):
    with client.session_transaction() as session:
        return [message for _category, message in session.get("_flashes", [])]


def test_form_lists_on_shift_hats_first_and_marks_them(client, schedule):
    html = client.get("/report").get_data(as_text=True)

    order = [html.index(f'value="{hat_id}"') for hat_id in ("wizard", "saucer")]
    assert order == sorted(order)
    wizard = html.index('value="wizard"')
    saucer = html.index('value="saucer"')
    assert html.count("badge-hidden") == 5
    assert "badge-hidden" not in html[wizard : html.index("</label>", wizard)]
    assert "badge-hidden" in html[saucer : html.index("</label>", saucer)]


def test_form_lists_all_six_hats(client):
    html = client.get("/report").get_data(as_text=True)

    for hat_id in ("wizard", "saucer", "fuzzy", "slouch", "tricorn", "crown"):
        assert f'value="{hat_id}"' in html
    assert "Spiked crown" in html


def test_form_requires_a_hat(client):
    html = client.get("/report").get_data(as_text=True)

    radios = re.findall(r'<input\s[^>]*type="radio"[^>]*>', html)
    assert len(radios) == 6
    assert all(re.search(r"\srequired[\s/>]", radio) for radio in radios)


def test_form_gives_the_browser_the_server_messages(client):
    html = client.get("/report").get_data(as_text=True)

    assert f'data-pick-a-hat="{escape(PICK_A_HAT)}"' in html
    assert f'data-photo-required="{escape(PHOTO_REQUIRED)}"' in html


def test_form_prefills_the_reporter_from_the_cookie(client):
    client.set_cookie(NAME_COOKIE, "Grace Hopper", domain="localhost")

    html = client.get("/report").get_data(as_text=True)

    assert 'value="Grace Hopper"' in html


def test_form_has_a_camera_file_input(client):
    html = client.get("/report").get_data(as_text=True)

    assert 'type="file"' in html
    assert 'accept="image/*"' in html
    assert 'capture="environment"' in html
    assert 'enctype="multipart/form-data"' in html


def test_records_a_steal_with_a_photo(client, store, photos, clock, jpeg_bytes):
    response = post_report(client, jpeg=jpeg_bytes(size=(2400, 1800)))

    assert response.status_code == 303
    log = store.list_steal_log()
    assert len(log) == 1
    assert log[0].hat_id == "wizard"
    assert log[0].thief == "Ada Lovelace"
    assert log[0].stolen_at == clock.now
    assert log[0].recorded_by == "Grace"
    assert log[0].photo_id in photos.photos

    from PIL import Image

    stored = Image.open(io.BytesIO(photos.photos[log[0].photo_id]))
    assert stored.format == "JPEG"
    assert max(stored.size) == 1600


def test_redirects_to_the_public_page_with_a_confirmation(client, jpeg_bytes):
    response = post_report(client, jpeg=jpeg_bytes(size=(60, 40)))

    assert response.status_code == 303
    assert response.headers["Location"] == "/"
    assert flashes(client) == ["Thanks. Ada Lovelace stole the Wizard hat."]


def test_sets_the_name_cookie(client, jpeg_bytes):
    response = post_report(client, jpeg=jpeg_bytes(size=(60, 40)))

    cookie = next(
        header for header in response.headers.getlist("Set-Cookie") if NAME_COOKIE in header
    )
    assert "Grace" in cookie
    assert "HttpOnly" in cookie
    assert "SameSite=Lax" in cookie


def test_reporter_defaults_to_the_thief(client, store, jpeg_bytes):
    post_report(client, reporter="  ", jpeg=jpeg_bytes(size=(60, 40)))

    assert store.list_steal_log()[0].recorded_by == "Ada Lovelace"


def test_finds_an_existing_person_by_normalized_name(client, store, jpeg_bytes):
    post_report(client, thief="Ada Lovelace", jpeg=jpeg_bytes(size=(60, 40)))
    post_report(client, thief="  ada   LOVELACE ", jpeg=jpeg_bytes(size=(60, 40)))

    people = store.list_people()
    assert [person.name for person in people] == ["Ada Lovelace"]
    log = store.list_steal_log()
    assert {row.person_id for row in log} == {people[0].id}


def test_accepts_an_off_shift_report(client, store, schedule, jpeg_bytes):
    # At 10:30 the wizard is on shift and the crown is not; both are recorded.
    response = post_report(client, hat="crown", jpeg=jpeg_bytes(size=(60, 40)))

    assert response.status_code == 303
    assert store.list_steal_log()[0].hat_id == "crown"


def test_rejects_an_unknown_hat(client):
    response = post_report(client, hat="beanie", jpeg=b"")
    assert response.status_code == 400
    assert shows(response, PICK_A_HAT)


def test_rejects_a_blank_thief(client, jpeg_bytes):
    response = post_report(client, thief="", jpeg=jpeg_bytes(size=(60, 40)))
    assert response.status_code == 400
    assert shows(response, NAME_THE_THIEF)


def test_rejects_an_overlong_name(client, jpeg_bytes):
    response = post_report(client, thief="A" * 61, jpeg=jpeg_bytes(size=(60, 40)))
    assert response.status_code == 400
    assert shows(response, NAME_TOO_LONG)


def test_rejects_a_missing_photo(client, store):
    response = post_report(client)

    assert response.status_code == 400
    assert shows(response, PHOTO_REQUIRED)
    assert store.list_steal_log() == []


def test_rejects_a_file_that_is_not_an_image(client, store, photos):
    response = post_report(client, jpeg=b"this is not a photo")

    assert response.status_code == 400
    assert shows(response, PHOTO_UNREADABLE)
    assert store.list_steal_log() == []
    assert photos.photos == {}


def test_rejects_a_photo_over_10_mb(client, store, photos, settings):
    oversized = b"\xff\xd8\xff" + b"0" * settings.max_photo_bytes

    response = post_report(client, jpeg=oversized)

    assert response.status_code == 400
    assert shows(response, PHOTO_TOO_LARGE)
    assert store.list_steal_log() == []
    assert photos.photos == {}


def test_keeps_entered_values_after_an_error(client):
    response = post_report(client, hat="crown", thief="Ada", reporter="Grace", jpeg=b"not a photo")

    html = response.get_data(as_text=True)
    assert 'value="Ada"' in html
    assert 'value="Grace"' in html
    crown = html.index('value="crown"')
    assert "checked" in html[crown : html.index("</label>", crown)]


def test_stores_nothing_after_an_error(client, store, photos):
    post_report(client, jpeg=b"not a photo")

    assert store.list_steal_log() == []
    assert store.list_people() == []
    assert photos.photos == {}


@pytest.mark.parametrize("switch", ["fail_find_or_create", "fail_record_steal"])
def test_deletes_the_photo_when_recording_fails(app, store, photos, jpeg_bytes, switch):
    setattr(store, switch, True)
    app.config["PROPAGATE_EXCEPTIONS"] = False
    client = app.test_client()

    response = post_report(client, jpeg=jpeg_bytes(size=(60, 40)))

    assert response.status_code == 500
    assert photos.photos == {}
    assert store.list_steal_log() == []


def test_refuses_the_report_after_the_limit_in_ten_minutes(client, store, jpeg_bytes):
    photo = jpeg_bytes(size=(60, 40))
    for _ in range(REPORT_LIMIT):
        assert post_report(client, jpeg=photo).status_code == 303

    response = post_report(client, jpeg=photo, thief="Grace Hopper")

    assert response.status_code == 429
    assert shows(response, TOO_MANY_REPORTS)
    assert shows(response, "Grace Hopper")
    assert len(store.list_steal_log()) == REPORT_LIMIT


def test_accepts_reports_again_after_ten_minutes(client, clock, jpeg_bytes):
    photo = jpeg_bytes(size=(60, 40))
    for _ in range(REPORT_LIMIT):
        assert post_report(client, jpeg=photo).status_code == 303
    clock.set(clock() + timedelta(minutes=9, seconds=59))
    assert post_report(client, jpeg=photo).status_code == 429

    clock.set(clock() + timedelta(seconds=1))

    assert post_report(client, jpeg=photo).status_code == 303


def test_does_not_count_rejected_reports(client, jpeg_bytes):
    for _ in range(12):
        assert post_report(client, jpeg=None).status_code == 400

    for _ in range(REPORT_LIMIT):
        assert post_report(client, jpeg=jpeg_bytes(size=(60, 40))).status_code == 303


def test_limits_each_client_address_separately(client, jpeg_bytes):
    photo = jpeg_bytes(size=(60, 40))
    for _ in range(REPORT_LIMIT):
        client.post(
            "/report",
            data={"hat": "wizard", "thief": "Ada", "photo": (io.BytesIO(photo), "a.jpg")},
            content_type="multipart/form-data",
            headers={"X-Forwarded-For": "10.0.0.1, 203.0.113.5"},
        )

    def post_from(forwarded_for):
        return client.post(
            "/report",
            data={"hat": "wizard", "thief": "Ada", "photo": (io.BytesIO(photo), "a.jpg")},
            content_type="multipart/form-data",
            headers={"X-Forwarded-For": forwarded_for},
        )

    assert post_from("203.0.113.5").status_code == 429
    assert post_from("203.0.113.6").status_code == 303
    assert post_report(client, jpeg=photo).status_code == 303


def test_form_lists_a_hat_added_mid_game(client, sombrero):
    html = client.get("/report").get_data(as_text=True)

    assert f'value="{SOMBRERO_ID}"' in html
    assert SOMBRERO_NAME in html


def test_records_a_report_of_a_hat_added_mid_game(client, store, sombrero, jpeg_bytes):
    response = post_report(client, hat=SOMBRERO_ID, jpeg=jpeg_bytes(size=(60, 40)))

    assert response.status_code == 303
    (row,) = store.list_steal_log()
    assert row.hat_id == SOMBRERO_ID
