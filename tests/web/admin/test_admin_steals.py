"""Recording a steal, the steal log, and deleting. Ported from the
recordStealAction and deleteStealAction cases in
port:src/app/admin/actions.test.ts.
"""

import re

import pytest

from hat_tricks.score import Steal
from tests.web.admin.conftest import text
from tests.web.conftest import pacific

STEALS = "/admin/steals"
STEAL_ID = "11111111-1111-4111-8111-111111111111"


def record(client, **fields):
    return client.post(STEALS, data=fields)


class TestRecordSteal:
    def test_records_against_admin_at_now_by_default(self, admin_client, store, clock):
        response = record(admin_client, hat="tricorn", thief="Thief")
        assert response.status_code == 303
        assert response.headers["Location"] == "/admin"

        (row,) = store.list_steal_log()
        assert row.hat_id == "tricorn"
        assert row.thief == "Thief"
        assert row.stolen_at == clock.now
        assert row.recorded_by == "admin"
        assert row.photo_id is None
        assert "Thief stole the Pirate tricorn." in text(admin_client.get("/admin"))

    def test_reads_an_entered_time_as_pacific(self, admin_client, store):
        record(admin_client, hat="tricorn", thief="Thief", stolen_at="2020-01-01T09:00")
        (row,) = store.list_steal_log()
        assert row.stolen_at == pacific("2020-01-01T09:00:00")

    def test_warns_but_records_when_the_hat_wasn_t_on_shift(self, admin_client, store, schedule):
        record(admin_client, hat="crown", thief="Thief")
        assert len(store.list_steal_log()) == 1
        body = text(admin_client.get("/admin"))
        assert "The Spiked crown wasn't on shift at that time." in body
        assert "Delete this steal if that's a mistake." in body

    def test_still_reports_success_if_the_off_shift_check_can_t_read_the_schedule(
        self, admin_client, store
    ):
        store.fail_load_schedule = True
        response = record(admin_client, hat="crown", thief="Thief")
        assert response.status_code == 303
        assert len(store.list_steal_log()) == 1
        body = text(admin_client.get("/admin"))
        assert "Thief stole the Spiked crown." in body
        assert "wasn't on shift" not in body

    def test_creates_a_person_for_a_new_name(self, admin_client, store):
        record(admin_client, hat="tricorn", thief="  ada   LOVELACE ")
        (person,) = store.list_people()
        assert person.name == "ada LOVELACE"

        record(admin_client, hat="crown", thief="Ada Lovelace")
        assert [p.id for p in store.list_people()] == [person.id]
        assert {row.person_id for row in store.list_steal_log()} == {person.id}

    @pytest.mark.parametrize(
        ("fields", "message"),
        [
            ({"hat": "fedora", "thief": "Thief"}, "Pick which hat"),
            ({"hat": "wizard", "thief": "  "}, "Pick who"),
            ({"hat": "wizard", "thief": "Thief", "stolen_at": "soon"}, "isn't valid"),
            (
                {"hat": "wizard", "thief": "Thief", "stolen_at": "2999-01-01T00:00"},
                "in the future",
            ),
            ({"hat": "wizard", "thief": "x" * 61}, "at most 60 characters"),
        ],
    )
    def test_rejects_bad_input(self, admin_client, store, fields, message):
        response = record(admin_client, **fields)
        assert response.status_code == 400
        assert message in text(response)
        assert store.list_steal_log() == []
        assert store.list_people() == []

    def test_keeps_entered_values_after_an_error(self, admin_client):
        response = record(admin_client, hat="wizard", thief="Thief", stolen_at="soon")
        body = text(response)
        assert 'value="Thief"' in body
        assert 'value="soon"' in body

    def test_datalist_lists_known_names(self, admin_client, store):
        store.find_or_create_person("Ada Lovelace")
        store.find_or_create_person("Grace Hopper")
        body = text(admin_client.get("/admin"))
        assert 'id="known-people"' in body
        assert '<option value="Ada Lovelace"></option>' in body
        assert '<option value="Grace Hopper"></option>' in body


class TestStealLog:
    def test_shows_the_count_the_hat_and_the_time(self, admin_client, store):
        record(admin_client, hat="tricorn", thief="Thief")
        body = text(admin_client.get("/admin"))
        assert "Steals (1)" in body
        assert "Pirate tricorn · Wed 10:30 AM · by admin" in body

    def test_says_when_there_are_no_steals(self, admin_client):
        assert "No steals recorded yet." in text(admin_client.get("/admin"))

    def test_log_flags_off_shift_steals(self, admin_client, store, schedule):
        record(admin_client, hat="wizard", thief="OnShift")
        record(admin_client, hat="crown", thief="OffShift")
        body = text(admin_client.get("/admin"))
        assert body.count("Off shift") == 1

    def test_log_shows_the_reporter_and_photo(self, admin_client, store, photos, clock):
        photo_id = photos.put(b"not really a jpeg")
        person = store.find_or_create_person("Ada")
        store.record_steal(
            Steal(hat_id="wizard", user_id=person.id, stolen_at=clock.now),
            recorded_by="Grace",
            photo_id=photo_id,
        )
        body = text(admin_client.get("/admin"))
        assert "by Grace" in body
        assert f"/photos/{photo_id}.jpg" in body

    def test_log_thumbnails_load_lazily(self, admin_client, store, photos, clock):
        photo_id = photos.put(b"not really a jpeg")
        person = store.find_or_create_person("Ada")
        store.record_steal(
            Steal(hat_id="wizard", user_id=person.id, stolen_at=clock.now),
            recorded_by="Grace",
            photo_id=photo_id,
        )
        body = text(admin_client.get("/admin"))
        thumbnail = re.search(r'<img [^>]*class="log-photo"[^>]*>', body)
        assert thumbnail, "no thumbnail in the log"
        assert 'loading="lazy"' in thumbnail.group(0)
        assert 'decoding="async"' in thumbnail.group(0)


class TestDeleteSteal:
    def test_deletes_a_steal_and_its_photo(self, admin_client, store, photos, clock):
        photo_id = photos.put(b"not really a jpeg")
        person = store.find_or_create_person("Ada")
        steal_id = store.record_steal(
            Steal(hat_id="wizard", user_id=person.id, stolen_at=clock.now),
            recorded_by="Grace",
            photo_id=photo_id,
        )
        response = admin_client.post(f"{STEALS}/{steal_id}/delete")
        assert response.status_code == 303
        assert response.headers["Location"] == "/admin"
        assert store.list_steal_log() == []
        assert photos.photos == {}
        assert "Deleted" in text(admin_client.get("/admin"))

    def test_deletes_the_steal_even_if_its_photo_cannot_be_deleted(
        self, app, admin_client, store, photos, clock, monkeypatch, caplog
    ):
        photo_id = photos.put(b"not really a jpeg")
        person = store.find_or_create_person("Ada")
        steal_id = store.record_steal(
            Steal(hat_id="wizard", user_id=person.id, stolen_at=clock.now),
            recorded_by="Grace",
            photo_id=photo_id,
        )

        def broken_delete(_photo_id):
            raise OSError("bucket unavailable")

        monkeypatch.setattr(photos, "delete", broken_delete)
        app.config["PROPAGATE_EXCEPTIONS"] = False

        response = admin_client.post(f"{STEALS}/{steal_id}/delete")

        assert response.status_code == 303
        assert store.list_steal_log() == []
        assert "Deleted" in text(admin_client.get("/admin"))
        assert any(photo_id in record.getMessage() and record.exc_info for record in caplog.records)

    def test_delete_with_a_malformed_id_says_the_steal_is_gone(self, admin_client, store, clock):
        person = store.find_or_create_person("Ada")
        store.record_steal(
            Steal(hat_id="wizard", user_id=person.id, stolen_at=clock.now), recorded_by="admin"
        )
        response = admin_client.post(f"{STEALS}/not-an-id/delete")
        assert response.status_code == 303
        assert len(store.list_steal_log()) == 1
        assert "That steal is gone." in text(admin_client.get("/admin"))

    def test_delete_of_a_steal_that_is_already_gone(self, admin_client, store):
        response = admin_client.post(f"{STEALS}/{STEAL_ID}/delete")
        assert response.status_code == 303
        assert "That steal is gone." in text(admin_client.get("/admin"))
