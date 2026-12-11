"""Merging two player names in the admin, for misspelled self-reports."""

import re

import pytest

from hat_tricks.score import Steal
from tests.web.admin.conftest import text
from tests.web.conftest import pacific

MERGE = "/admin/players/merge"


def merge(client, **fields):
    return client.post(MERGE, data=fields)


def add_steal(store, hat_id, name, at):
    person = store.find_or_create_person(name)
    store.record_steal(Steal(hat_id=hat_id, user_id=person.id, stolen_at=at), recorded_by="admin")
    return person


def overall_rows(html):
    """(name, steals, points) for each row of the Overall leaderboard."""
    board = html.split('<h3 class="board-title">Overall</h3>', 1)[1].split("</table>", 1)[0]
    return re.findall(
        r'<td class="board-name">([^<]*)</td>\s*'
        r'<td class="board-number">(\d+)</td>\s*'
        r'<td class="board-number">(\d+)</td>',
        board,
    )


class TestMergeForm:
    def test_the_admin_page_offers_the_merge_form(self, admin_client, store):
        store.find_or_create_person("Ada Lovelace")
        body = text(admin_client.get("/admin"))
        assert "Merge players" in body
        assert f'action="{MERGE}"' in body
        assert body.count('list="known-people"') == 3
        assert '<option value="Ada Lovelace"></option>' in body


class TestMerge:
    def test_merges_and_names_both_players(self, admin_client, store):
        away = add_steal(store, "wizard", "Adaa", pacific("2020-01-01T10:05:00"))
        keep = store.find_or_create_person("Ada")

        response = merge(admin_client, from_name="Adaa", into_name="Ada", confirm="on")

        assert response.status_code == 303
        assert response.headers["Location"] == "/admin"
        assert [person.id for person in store.list_people()] == [keep.id]
        assert [row.person_id for row in store.list_steal_log()] == [keep.id]
        assert away.id != keep.id
        assert "Merged Adaa into Ada." in text(admin_client.get("/admin"))

    def test_matches_names_however_they_are_spaced_and_cased(self, admin_client, store):
        add_steal(store, "wizard", "Adaa", pacific("2020-01-01T10:05:00"))
        keep = store.find_or_create_person("Ada Lovelace")

        response = merge(
            admin_client, from_name="  ADAA ", into_name="ada   lovelace", confirm="on"
        )

        assert response.status_code == 303
        assert [person.id for person in store.list_people()] == [keep.id]

    def test_leaves_the_kept_display_name_alone(self, admin_client, store):
        store.find_or_create_person("Adaa")
        store.find_or_create_person("Ada Lovelace")

        merge(admin_client, from_name="Adaa", into_name="Ada Lovelace", confirm="on")

        assert [person.name for person in store.list_people()] == ["Ada Lovelace"]

    def test_the_leaderboard_shows_one_combined_row(self, admin_client, client, store, schedule):
        add_steal(store, "wizard", "Adaa", pacific("2020-01-01T10:05:00"))
        add_steal(store, "wizard", "Ada", pacific("2020-01-01T10:10:00"))

        before = overall_rows(client.get("/").get_data(as_text=True))
        assert sorted(before) == [("Ada", "1", "5"), ("Adaa", "1", "5")]

        merge(admin_client, from_name="Adaa", into_name="Ada", confirm="on")

        assert overall_rows(client.get("/").get_data(as_text=True)) == [("Ada", "2", "10")]


class TestMergeRefusals:
    def test_without_the_checkbox_nothing_is_merged(self, admin_client, store):
        store.find_or_create_person("Adaa")
        store.find_or_create_person("Ada")

        response = merge(admin_client, from_name="Adaa", into_name="Ada")

        assert response.status_code == 400
        assert "Tick the box to confirm the merge." in text(response)
        assert len(store.list_people()) == 2

    @pytest.mark.parametrize(
        ("from_name", "into_name", "missing"),
        [("Grace", "Ada", "Grace"), ("Adaa", "Grace", "Grace")],
    )
    def test_a_name_that_does_not_exist_is_refused(
        self, admin_client, store, from_name, into_name, missing
    ):
        store.find_or_create_person("Adaa")
        store.find_or_create_person("Ada")

        response = merge(admin_client, from_name=from_name, into_name=into_name, confirm="on")

        assert response.status_code == 400
        assert f'There\'s no player named "{missing}".' in text(response)
        assert len(store.list_people()) == 2

    def test_merging_a_name_into_itself_is_refused(self, admin_client, store):
        store.find_or_create_person("Ada")

        response = merge(admin_client, from_name="Ada", into_name="ada", confirm="on")

        assert response.status_code == 400
        assert "Those are the same player." in text(response)
        assert len(store.list_people()) == 1

    def test_blank_names_are_refused(self, admin_client, store):
        store.find_or_create_person("Ada")

        response = merge(admin_client, from_name="  ", into_name="Ada", confirm="on")

        assert response.status_code == 400
        assert "Pick the name to merge away and the name to keep." in text(response)
        assert len(store.list_people()) == 1

    def test_a_store_that_cannot_finish_the_merge_is_refused(self, admin_client, store):
        store.find_or_create_person("Adaa")
        store.find_or_create_person("Ada")
        store.fail_merge_people = True

        response = merge(admin_client, from_name="Adaa", into_name="Ada", confirm="on")

        assert response.status_code == 400
        assert "The merge didn't happen. Reload the page and try again." in text(response)
        assert len(store.list_people()) == 2

    def test_keeps_the_entered_names_after_an_error(self, admin_client, store):
        store.find_or_create_person("Ada")

        response = merge(admin_client, from_name="Adaa", into_name="Ada", confirm="on")

        body = text(response)
        assert 'value="Adaa"' in body
        assert 'value="Ada"' in body
