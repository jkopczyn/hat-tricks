"""The server-rendered schedule editor. The save cases are ported from the
saveScheduleAction cases in port:src/app/admin/actions.test.ts, through the
form fields instead of a JSON draft.
"""

import json
import re

import pytest

from tests.web.admin.conftest import (
    app_with,
    editor_row,
    schedule_form,
    signed_in_client,
    text,
)
from tests.web.conftest import RAW_SCHEDULE, SOMBRERO_ID, ZERO_HAT_SCHEDULE

SCHEDULE = "/admin/schedule"

TWO_ROWS = (
    editor_row("2020-01-03T18:00", ("saucer",)),
    editor_row("2020-01-03T14:00", ("wizard",)),
)
TWO_ROWS_END = "2020-01-03T22:00"


def post(client, rows=(), end="", version=0, op="save"):
    return client.post(SCHEDULE, data=schedule_form(rows, end, version, op))


def checked(body: str, name: str) -> bool:
    """Whether the editor's checkbox with this id is ticked."""
    tag = re.search(rf"<input[^>]*id=\"{re.escape(name)}\"[^>]*>", body)
    assert tag, f"no {name} checkbox on the page"
    return "checked" in tag.group(0)


class TestSave:
    def test_saves_shifts_in_time_order_each_ending_at_the_next_start(self, admin_client, store):
        response = post(admin_client, TWO_ROWS, TWO_ROWS_END, version=0)
        assert response.status_code == 303
        assert response.headers["Location"] == "/admin"

        stored = store.load_schedule()
        assert json.loads(stored.raw) == [
            {
                "start": "2020-01-03T22:00:00.000Z",
                "end": "2020-01-04T02:00:00.000Z",
                "hats": ["wizard"],
            },
            {
                "start": "2020-01-04T02:00:00.000Z",
                "end": "2020-01-04T06:00:00.000Z",
                "hats": ["saucer"],
            },
        ]
        assert stored.version == 1
        assert "Schedule saved." in text(admin_client.get("/admin"))

    def test_reports_a_refused_save(self, admin_client, store):
        response = post(admin_client, TWO_ROWS, TWO_ROWS_END, version=3)
        assert response.status_code == 400
        assert "couldn't be saved" in text(response)
        assert store.load_schedule().raw is None

    @pytest.mark.parametrize(
        ("rows", "end", "message"),
        [
            ((editor_row("", ("wizard",)),), "2020-01-03T22:00", "Shift 1 needs"),
            ((editor_row("2020-01-03T14:00", ("wizard",)),), "", "The last shift's end needs"),
            (
                (
                    editor_row("2020-01-03T14:00", ("wizard",)),
                    editor_row("2020-01-03T14:00", ("crown",)),
                ),
                "2020-01-03T22:00",
                "Two shifts start",
            ),
            (
                (editor_row("2020-01-03T14:00", ("wizard",)),),
                "2020-01-03T13:00",
                "end must be after start",
            ),
            (
                (editor_row("2020-01-03T14:00", ("fedora",)),),
                "2020-01-03T22:00",
                "unknown hat",
            ),
        ],
    )
    def test_rejects_a_bad_draft(self, admin_client, store, rows, end, message):
        response = post(admin_client, rows, end, version=0)
        assert response.status_code == 400
        assert message in text(response)
        assert store.load_schedule().raw is None

    def test_clears_with_an_empty_draft(self, admin_client, store):
        response = post(admin_client, (), "", version=0)
        assert response.status_code == 303
        assert store.load_schedule().raw == "[]"

    def test_rejects_malformed_form_fields(self, admin_client, store):
        response = post(admin_client, TWO_ROWS, TWO_ROWS_END, version="later")
        assert response.status_code == 400
        assert "That schedule couldn't be read." in text(response)
        assert store.load_schedule().raw is None

    def test_rejects_an_unknown_op(self, admin_client, store):
        response = post(admin_client, TWO_ROWS, TWO_ROWS_END, version=0, op="launch")
        assert response.status_code == 400
        assert store.load_schedule().raw is None


class TestNoHatsCheckbox:
    def test_refuses_a_row_with_no_hats_unless_marked(self, admin_client, store):
        rows = (editor_row("2020-01-03T14:00"),)
        response = post(admin_client, rows, "2020-01-03T22:00", version=0)
        assert response.status_code == 400
        assert "Shift 1 has no hats. Pick at least one, or tick 'No hats this shift'." in text(
            response
        )
        assert store.load_schedule().raw is None

    def test_saves_a_shift_marked_no_hats(self, admin_client, store):
        rows = (
            editor_row("2020-01-03T14:00", ("wizard",)),
            editor_row("2020-01-03T18:00", (), no_hats=True),
        )
        response = post(admin_client, rows, "2020-01-03T22:00", version=0)
        assert response.status_code == 303
        assert [shift["hats"] for shift in json.loads(store.load_schedule().raw)] == [
            ["wizard"],
            [],
        ]

    def test_refuses_a_row_with_hats_marked_no_hats(self, admin_client, store):
        rows = (editor_row("2020-01-03T14:00", ("wizard",), no_hats=True),)
        response = post(admin_client, rows, "2020-01-03T22:00", version=0)
        assert response.status_code == 400
        assert "Shift 1 has hats but is marked 'No hats this shift'." in text(response)
        assert store.load_schedule().raw is None

    def test_shows_a_stored_zero_hat_shift_as_marked(self, admin_client, store):
        assert store.save_schedule(ZERO_HAT_SCHEDULE, 0, "admin")
        body = text(admin_client.get("/admin"))
        assert checked(body, "row-0-hats-wizard")
        assert not checked(body, "row-0-no-hats")
        assert checked(body, "row-1-no-hats")

    def test_a_row_added_in_the_editor_starts_unmarked(self, admin_client):
        rows = (editor_row("2020-01-03T14:00", ("wizard",)),)
        body = text(post(admin_client, rows, "2020-01-03T18:00", version=0, op="add"))
        assert not checked(body, "row-1-no-hats")


class TestEditing:
    def test_add_appends_a_row_without_saving(self, admin_client, store):
        rows = (editor_row("2020-01-03T14:00", ("wizard",)),)
        response = post(admin_client, rows, "2020-01-03T18:00", version=0, op="add")
        assert response.status_code == 200
        body = text(response)
        assert 'name="row-1-start"' in body
        assert 'value="2020-01-03T18:00"' in body
        assert store.load_schedule().raw is None

    def test_remove_drops_a_row_without_saving(self, admin_client, store):
        rows = (
            editor_row("2020-01-03T14:00", ("wizard",)),
            editor_row("2020-01-03T18:00", ("saucer",)),
        )
        response = post(admin_client, rows, "2020-01-03T22:00", version=0, op="remove-0")
        assert response.status_code == 200
        body = text(response)
        assert 'name="row-1-start"' not in body
        assert checked(body, "row-0-hats-saucer")
        assert store.load_schedule().raw is None

    def test_shows_the_stored_shifts_and_version(self, admin_client, store):
        assert store.save_schedule(RAW_SCHEDULE, 0, "admin")
        body = text(admin_client.get("/admin"))
        assert 'value="2020-01-01T10:00"' in body
        assert 'value="2020-01-01T14:00"' in body
        assert '<input type="hidden" name="version" value="1" />' in body

    def test_enter_in_a_field_saves(self, admin_client, store):
        # Enter submits with the form's first submit button, so that must be a save.
        assert store.save_schedule(RAW_SCHEDULE, 0, "admin")
        body = text(admin_client.get("/admin"))
        form = re.search(r'<form class="editor"[^>]*>(.*?)</form>', body, re.DOTALL)
        assert form, "no schedule form on the page"
        first = re.search(r'<(button|input)\b[^>]*type="submit"[^>]*>', form.group(1))
        assert first, "no submit button in the schedule form"
        assert 'name="op"' in first.group(0)
        assert 'value="save"' in first.group(0)
        assert "visually-hidden" in first.group(0)
        assert "display:none" not in first.group(0).replace(" ", "")

    def test_warns_when_the_saved_schedule_cannot_be_read(self, admin_client, store):
        assert store.save_schedule("nonsense", 0, "admin")
        body = text(admin_client.get("/admin"))
        assert (
            "The saved schedule can't be read, so the public page is treating it as empty." in body
        )


class TestScheduleOverride:
    @pytest.fixture
    def override_client(self, settings, store, photos, clock):
        app = app_with(settings, store, photos, clock, schedule_override=RAW_SCHEDULE)
        return signed_in_client(app)

    def test_editor_is_read_only_with_a_schedule_override(self, override_client):
        body = text(override_client.get("/admin"))
        assert "The schedule is set by HAT_TRICKS_SCHEDULE and can't be edited here." in body
        assert "Save schedule" not in body
        assert 'name="row-0-start"' not in body
        assert "Wizard hat" in body

    def test_save_is_refused_with_a_schedule_override(self, override_client, store):
        response = post(override_client, TWO_ROWS, TWO_ROWS_END, version=0)
        assert response.status_code == 400
        assert "couldn't be saved" in text(response)
        assert store.load_schedule().raw is None


def test_editor_offers_a_hat_added_mid_game(admin_client, sombrero, schedule):
    body = text(admin_client.get("/admin"))

    assert checked(body, f"row-0-hats-{SOMBRERO_ID}") is False
    assert f'value="{SOMBRERO_ID}"' in body


def test_saves_a_shift_with_a_hat_added_mid_game(admin_client, store, sombrero):
    rows = (editor_row("2020-01-03T14:00", (SOMBRERO_ID,)),)

    response = post(admin_client, rows, end="2020-01-03T22:00")

    assert response.status_code == 303
    assert json.loads(store.load_schedule().raw)[0]["hats"] == [SOMBRERO_ID]
