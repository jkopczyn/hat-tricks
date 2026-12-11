"""The public page at /."""

import json
import re
from urllib.parse import urlencode

from hat_tricks.hats import HATS
from hat_tricks.score import Steal
from tests.web.conftest import (
    RAW_SCHEDULE,
    SOMBRERO_ID,
    SOMBRERO_NAME,
    SOMBRERO_PHOTO,
    SOMBRERO_SCHEDULE,
    ZERO_HAT_SCHEDULE,
    pacific,
)
from tests.web.rules_text import RULE_BODIES


def add_steal(store, hat_id, name, at, photo_id=None):
    person = store.find_or_create_person(name)
    store.record_steal(
        Steal(hat_id=hat_id, user_id=person.id, stolen_at=at),
        recorded_by="admin",
        photo_id=photo_id,
    )
    return person


def page(client, **params):
    query = f"?{urlencode(params)}" if params else ""
    response = client.get(f"/{query}")
    assert response.status_code == 200
    return response.get_data(as_text=True)


def without_recent_steals(html):
    """The page with the recent steals section cut out."""
    marker = '<section class="section" id="recent-steals">'
    start = html.index(marker)
    end = html.index("</section>", start) + len("</section>")
    return html[:start] + html[end:]


def assert_no_hats(html, hat_ids=None):
    for hat in HATS:
        if hat_ids is not None and hat.id not in hat_ids:
            continue
        assert hat.id not in html, hat.id
        assert hat.name not in html, hat.name
        assert f"/images/hat-tricks/{hat.id}." not in html, hat.id


def test_renders_the_on_shift_hat_and_clock(client, store, schedule, clock):
    add_steal(store, "wizard", "Ada", pacific("2020-01-01T10:05:00"))

    html = page(client)

    assert "Wizard hat" in html
    assert "Last stolen by Ada at Wed 10:05 AM" in html
    assert "This shift ends at Wed 11:00 AM" in html
    assert "The shift after that ends at Wed 12:00 PM" in html
    assert 'data-refresh-at="2020-01-01T19:00:00.000Z"' in html
    assert 'data-now-iso="2020-01-01T18:30:00.000Z"' in html


def test_page_keeps_hats_that_are_not_on_shift_out_of_the_on_state_page(client, store, schedule):
    add_steal(store, "wizard", "Ada", pacific("2020-01-01T10:05:00"))

    html = page(client)

    assert_no_hats(html, {"crown", "fuzzy", "tricorn", "saucer", "slouch"})


def test_page_keeps_every_hat_out_of_the_off_state_page(client, schedule, clock):
    clock.set(pacific("2020-01-01T09:30:00"))

    html = page(client)

    assert_no_hats(html)
    assert "stack.svg" in html


def test_page_keeps_every_hat_out_of_a_zero_hat_shift(client, store, clock):
    assert store.save_schedule(ZERO_HAT_SCHEDULE, 0, "admin")
    clock.set(pacific("2020-01-01T11:30:00"))

    html = page(client)

    assert_no_hats(html)
    assert "Next shift starts at Wed 12:00 PM" in html


def test_page_never_contains_other_shift_boundaries(client, schedule):
    html = page(client)

    for forbidden in (
        "2020-01-01T21:00:00.000Z",
        "2020-01-01T22:00:00.000Z",
        "Wed 1:00 PM",
        "Wed 2:00 PM",
    ):
        assert forbidden not in html, forbidden


def test_recent_steals_are_the_only_place_an_off_shift_hat_appears(client, store, schedule):
    add_steal(store, "crown", "Ada", pacific("2020-01-01T10:10:00"))

    html = page(client)

    assert "Spiked crown" in html
    assert_no_hats(without_recent_steals(html), {"crown"})


def test_shows_the_off_state_message(client, schedule, clock):
    clock.set(pacific("2020-01-01T09:30:00"))

    html = page(client)

    assert "No hats can be stolen right now. Next shift starts at Wed 10:00 AM." in " ".join(
        html.split()
    )
    assert 'data-refresh-at="2020-01-01T18:00:00.000Z"' in html


def test_shows_the_done_state_with_all_six_leaderboards(client, schedule, clock):
    clock.set(pacific("2020-01-01T15:00:00"))

    html = page(client)

    assert "The game is over." in html
    for hat in HATS:
        assert hat.name in html
    assert "data-refresh-at" not in html


def test_shows_the_standing_tricorn_when_no_schedule_is_posted(client):
    html = page(client)

    assert "Pirate tricorn" in html
    assert "No shift schedule is posted, so this hat can be stolen at any time." in html
    assert_no_hats(html, {"wizard", "saucer", "fuzzy", "slouch", "crown"})


def test_shows_not_stolen_yet_and_last_stolen_by(client, store, schedule):
    html = page(client)
    assert "Not stolen yet" in html

    add_steal(store, "wizard", "Ada", pacific("2020-01-01T10:05:00"))
    html = page(client)
    assert "Last stolen by Ada at Wed 10:05 AM" in html


def test_shows_no_steals_yet_on_an_empty_leaderboard(client, schedule):
    html = page(client)

    assert "No steals yet." in html


def test_copies_the_rules_text_as_written(client):
    html = page(client)

    for body in RULE_BODIES:
        assert body in html


def test_links_to_the_report_page(client):
    html = page(client)

    assert 'href="/report"' in html
    assert "Report a steal" in html


def test_lists_at_most_twelve_recent_steals_newest_first(client, store, schedule):
    for minute in range(13):
        add_steal(
            store,
            "wizard",
            f"Thief {minute:02d}",
            pacific(f"2020-01-01T10:{minute:02d}:00"),
        )

    html = page(client)
    section = html[html.index('id="recent-steals"') :]
    section = section[: section.index("</section>")]

    assert section.count('class="steal"') == 12
    assert "Thief 00" not in section
    assert section.index("Thief 12") < section.index("Thief 11")


def test_recent_steal_without_a_photo_shows_the_hat_art(client, store, schedule, photos):
    add_steal(store, "wizard", "Ada", pacific("2020-01-01T10:05:00"))
    with_photo = store.find_or_create_person("Grace")
    photo_id = photos.put(b"not really a jpeg")
    add_steal(store, "wizard", with_photo.name, pacific("2020-01-01T10:06:00"), photo_id)

    html = page(client)
    section = html[html.index('id="recent-steals"') :]

    assert f'src="/photos/{photo_id}.jpg"' in section
    assert 'src="/images/hat-tricks/wizard.svg"' in section


def test_preview_overrides_change_the_schedule_clock_and_steals(client):
    html = page(
        client,
        schedule=RAW_SCHEDULE,
        now="2020-01-01T19:30:00.000Z",
        steals=json.dumps(
            [{"hatId": "crown", "userId": "u1", "stolenAt": "2020-01-01T18:05:00.000Z"}]
        ),
        names=json.dumps({"u1": "Ada"}),
    )

    assert "Spiked crown" in html
    assert "Sparkly fuzzy hat" in html
    assert "Last stolen by Ada at Wed 10:05 AM" in html
    assert 'data-now-iso="2020-01-01T19:30:00.000Z"' in html


def test_preview_overrides_are_ignored_in_production(production_app):
    client = production_app.test_client()

    html = page(client, schedule=RAW_SCHEDULE, now="2020-01-01T19:30:00.000Z")

    assert "Pirate tricorn" in html
    assert "Wizard hat" not in html


def test_preview_now_is_ignored_without_a_schedule(client, schedule):
    html = page(client, now="2020-01-01T21:30:00.000Z")

    assert "Wizard hat" in html
    assert 'data-now-iso="2020-01-01T18:30:00.000Z"' in html


def test_serves_hat_art_at_the_old_url(client):
    for name in ("wizard.svg", "wizard.jpg", "stack.svg"):
        response = client.get(f"/images/hat-tricks/{name}")
        assert response.status_code == 200


def test_serves_fonts_and_css(client):
    assert client.get("/static/css/site.css").status_code == 200
    assert client.get("/static/js/clock.js").status_code == 200
    assert client.get("/static/fonts/SpaceGrotesk-300-700.woff2").status_code == 200


def test_shows_the_card_of_a_hat_added_mid_game_while_it_is_on_shift(client, store, sombrero):
    assert store.save_schedule(SOMBRERO_SCHEDULE, 0, "admin")
    add_steal(store, sombrero.id, "Ada", pacific("2020-01-01T10:05:00"))

    html = page(client)

    assert SOMBRERO_NAME in html
    assert f"/photos/{SOMBRERO_PHOTO}.jpg" in html
    assert "Last stolen by Ada at Wed 10:05 AM" in html


def test_keeps_a_hat_added_mid_game_off_the_page_while_it_is_not_on_shift(
    client, store, sombrero, schedule
):
    html = page(client)

    assert SOMBRERO_NAME not in html
    assert SOMBRERO_ID not in html
    assert f"/photos/{SOMBRERO_PHOTO}.jpg" not in html


def test_scores_a_hat_added_mid_game_on_its_own_board(client, store, sombrero):
    assert store.save_schedule(SOMBRERO_SCHEDULE, 0, "admin")
    add_steal(store, sombrero.id, "Ada", pacific("2020-01-01T10:05:00"))

    html = page(client)

    boards = html.index("Leaderboards")
    assert SOMBRERO_NAME in html[boards:]


def test_overall_board_counts_a_bonus_for_someone_with_no_steals(client, store, schedule):
    adder = store.find_or_create_person("Grace")
    store.record_bonus(
        person_id=adder.id,
        points=5,
        reason="Added the Woven sombrero",
        awarded_at=pacific("2020-01-01T10:05:00"),
        recorded_by="admin",
    )

    html = page(client)

    overall = html.index("Overall")
    row = html.index("Grace", overall)
    assert "Grace" in html
    # The bonus is in the points column and counts as no steal.
    assert re.search(r'Grace</td>\s*<td class="board-number">0</td>', html[row - 40 :])
    assert "Added the Woven sombrero" not in html


def test_falls_back_to_the_builtin_hats_when_the_hat_list_cannot_be_read(
    client, store, sombrero, schedule
):
    store.fail_list_hats = True

    html = page(client)

    assert "Wizard hat" in html
    assert SOMBRERO_NAME not in html
