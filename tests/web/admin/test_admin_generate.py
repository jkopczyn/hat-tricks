"""The "Generate shifts" form: it fills the editor rows and saves nothing."""

import json
import re

from hat_tricks.hats import HAT_IDS
from tests.web.admin.conftest import app_with, signed_in_client, text
from tests.web.conftest import RAW_SCHEDULE

GENERATE = "/admin/schedule/generate"
SCHEDULE = "/admin/schedule"

START = "2020-01-02T12:00"
END = "2020-01-02T18:00"


def generate_form(
    start: str = START,
    end: str = END,
    minutes: str = "60",
    hats_per_shift: str = "2",
    null_shifts: str = "0",
    version: str = "0",
) -> dict:
    return {
        "gen-start": start,
        "gen-end": end,
        "gen-minutes": minutes,
        "gen-hats-per-shift": hats_per_shift,
        "gen-null-shifts": null_shifts,
        "version": version,
    }


def field_value(body: str, name: str) -> str:
    """The value attribute of the input with this name."""
    tag = re.search(rf"<input[^>]*name=\"{re.escape(name)}\"[^>]*>", body)
    assert tag, f"no {name} field on the page"
    value = re.search(r"value=\"([^\"]*)\"", tag.group(0))
    return value.group(1) if value else ""


def box_checked(body: str, element_id: str) -> bool:
    tag = re.search(rf"<input[^>]*id=\"{re.escape(element_id)}\"[^>]*>", body, re.DOTALL)
    assert tag, f"no {element_id} checkbox on the page"
    return "checked" in tag.group(0)


def editor_rows(body: str) -> list[dict]:
    """The editor as the page renders it: each row's start, hats and null box."""
    rows = []
    for index in range(100):
        if f'name="row-{index}-start"' not in body:
            break
        rows.append(
            {
                "start": field_value(body, f"row-{index}-start"),
                "hats": tuple(
                    hat for hat in HAT_IDS if box_checked(body, f"row-{index}-hats-{hat}")
                ),
                "no_hats": box_checked(body, f"row-{index}-no-hats"),
            }
        )
    return rows


def save_form(body: str) -> dict:
    """The fields the editor would post back, taken from the rendered page."""
    fields: dict[str, object] = {
        "version": field_value(body, "version"),
        "end": field_value(body, "end"),
        "op": "save",
    }
    for index, row in enumerate(editor_rows(body)):
        fields[f"row-{index}-start"] = row["start"]
        fields[f"row-{index}-hats"] = list(row["hats"])
        if row["no_hats"]:
            fields[f"row-{index}-no-hats"] = "on"
    return fields


class TestFillsTheEditor:
    def test_fills_the_editor_rows_without_saving(self, admin_client, store):
        response = admin_client.post(GENERATE, data=generate_form())
        assert response.status_code == 200

        rows = editor_rows(text(response))
        assert [row["start"] for row in rows] == [
            "2020-01-02T12:00",
            "2020-01-02T13:00",
            "2020-01-02T14:00",
            "2020-01-02T15:00",
            "2020-01-02T16:00",
            "2020-01-02T17:00",
        ]
        assert all(len(row["hats"]) == 2 for row in rows)
        assert field_value(text(response), "end") == END

        stored = store.load_schedule()
        assert stored.version == 0
        assert stored.raw in (None, "")

    def test_leaves_an_already_saved_schedule_alone(self, admin_client, store, schedule):
        version = store.load_schedule().version
        admin_client.post(GENERATE, data=generate_form(version=str(version)))
        stored = store.load_schedule()
        assert json.loads(stored.raw) == json.loads(RAW_SCHEDULE)
        assert stored.version == version

    def test_keeps_the_version_so_the_save_still_checks_it(self, admin_client, store, schedule):
        version = store.load_schedule().version
        response = admin_client.post(GENERATE, data=generate_form(version=str(version)))
        assert field_value(text(response), "version") == str(version)

    def test_ticks_the_null_shift_box_on_the_shifts_with_no_hats(self, admin_client):
        response = admin_client.post(GENERATE, data=generate_form(null_shifts="2"))
        rows = editor_rows(text(response))
        empty = [row for row in rows if not row["hats"]]
        assert len(empty) == 2
        assert all(row["no_hats"] for row in empty)
        assert not any(row["no_hats"] for row in rows if row["hats"])
        assert rows[0]["hats"]

    def test_the_generated_rows_can_be_saved_as_they_are(self, admin_client, store):
        generated = admin_client.post(GENERATE, data=generate_form(null_shifts="2"))
        response = admin_client.post(SCHEDULE, data=save_form(text(generated)))
        assert response.status_code == 303

        shifts = json.loads(store.load_schedule().raw)
        assert len(shifts) == 6
        assert shifts[0]["start"] == "2020-01-02T20:00:00.000Z"
        assert shifts[-1]["end"] == "2020-01-03T02:00:00.000Z"
        assert sum(1 for shift in shifts if not shift["hats"]) == 2

    def test_puts_no_hats_on_any_shift_when_hats_per_shift_is_zero(self, admin_client):
        response = admin_client.post(GENERATE, data=generate_form(hats_per_shift="0"))
        rows = editor_rows(text(response))
        assert len(rows) == 6
        assert all(row["hats"] == () and row["no_hats"] for row in rows)

    def test_replaces_the_rows_that_were_there_before(self, admin_client, schedule):
        response = admin_client.post(GENERATE, data=generate_form(end="2020-01-02T14:00"))
        assert len(editor_rows(text(response))) == 2

    def test_the_form_opens_on_the_times_of_the_stored_schedule(self, admin_client, schedule):
        body = text(admin_client.get("/admin"))
        assert field_value(body, "gen-start") == "2020-01-01T10:00"
        assert field_value(body, "gen-end") == "2020-01-01T14:00"


class TestRefusals:
    def refused(self, admin_client, store, **changes):
        response = admin_client.post(GENERATE, data=generate_form(**changes))
        assert response.status_code == 400
        assert store.load_schedule().version == 0
        return text(response)

    def test_refuses_a_missing_start(self, admin_client, store):
        assert "date and time" in self.refused(admin_client, store, start="")

    def test_refuses_a_missing_end(self, admin_client, store):
        assert "date and time" in self.refused(admin_client, store, end="")

    def test_refuses_times_that_are_not_valid(self, admin_client, store):
        assert "date and time" in self.refused(admin_client, store, start="whenever")

    def test_refuses_a_shift_length_that_is_not_a_number(self, admin_client, store):
        assert "whole number" in self.refused(admin_client, store, minutes="an hour")

    def test_refuses_hats_per_shift_that_is_not_a_number(self, admin_client, store):
        assert "whole number" in self.refused(admin_client, store, hats_per_shift="two")

    def test_refuses_null_shifts_that_are_not_a_number(self, admin_client, store):
        assert "whole number" in self.refused(admin_client, store, null_shifts="a few")

    def test_refuses_more_hats_per_shift_than_there_are_hats(self, admin_client, store):
        body = self.refused(admin_client, store, hats_per_shift=str(len(HAT_IDS) + 1))
        assert f"between 0 and {len(HAT_IDS)}" in body

    def test_refuses_a_window_shorter_than_one_shift(self, admin_client, store):
        body = self.refused(admin_client, store, end="2020-01-02T12:30", minutes="60")
        assert "shorter than one shift" in body

    def test_refuses_an_end_before_the_start(self, admin_client, store):
        body = self.refused(admin_client, store, end="2020-01-02T06:00")
        assert "has to end after" in body

    def test_refuses_more_null_shifts_than_there_is_room_for(self, admin_client, store):
        body = self.refused(admin_client, store, null_shifts="6")
        assert "null shifts" in body

    def test_keeps_the_numbers_the_admin_typed_after_a_refusal(self, admin_client, store):
        response = admin_client.post(GENERATE, data=generate_form(minutes="45", start=""))
        body = text(response)
        assert field_value(body, "gen-minutes") == "45"
        assert field_value(body, "gen-end") == END


class TestGating:
    def test_needs_a_session(self, client):
        response = client.post(GENERATE, data=generate_form())
        assert response.status_code == 303
        assert response.headers["Location"] == "/admin/sign-in"

    def test_is_not_offered_when_the_schedule_comes_from_the_environment(
        self, settings, store, photos, clock
    ):
        app = app_with(settings, store, photos, clock, schedule_override=RAW_SCHEDULE)
        client = signed_in_client(app)
        assert 'name="gen-start"' not in text(client.get("/admin"))

    def test_refuses_to_generate_when_the_schedule_comes_from_the_environment(
        self, settings, store, photos, clock
    ):
        app = app_with(settings, store, photos, clock, schedule_override=RAW_SCHEDULE)
        client = signed_in_client(app)
        response = client.post(GENERATE, data=generate_form())
        assert response.status_code == 400
        assert store.load_schedule().raw in (None, "")


class TestDaylightSaving:
    # The editor's rows are Pacific wall-clock times, so the hour that repeats
    # when daylight saving ends cannot be written down there. A window across
    # that hour is refused instead of filling the rows with a pattern that the
    # editor would reject on save.
    FALL_BACK = {"start": "2026-11-01T00:00", "end": "2026-11-01T06:00"}

    def test_refuses_a_window_that_crosses_the_end_of_daylight_saving(self, admin_client, store):
        response = admin_client.post(GENERATE, data=generate_form(**self.FALL_BACK))
        assert response.status_code == 400
        assert "daylight saving" in text(response)
        assert store.load_schedule().raw in (None, "")

    def test_fills_the_rows_for_a_window_that_stops_before_the_change(self, admin_client):
        response = admin_client.post(
            GENERATE, data=generate_form(start="2026-11-01T00:00", end="2026-11-01T01:00")
        )
        assert response.status_code == 200
        assert len(editor_rows(text(response))) == 1

    def test_refuses_an_absurd_shift_length_instead_of_failing(self, admin_client, store):
        response = admin_client.post(GENERATE, data=generate_form(minutes="9" * 20))
        assert response.status_code == 400
        assert "shorter than one shift" in text(response)
