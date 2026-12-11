"""The public page at /."""

import json
from urllib.parse import urlencode

from hat_tricks.hats import HATS
from hat_tricks.score import MID_SELFIE_POINTS, Steal
from hat_tricks.web.support import NAME_COOKIE
from tests.web.conftest import RAW_SCHEDULE, ZERO_HAT_SCHEDULE, pacific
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


def section(html, section_id):
    """The one section of the page with this id."""
    start = html.index(f'id="{section_id}"')
    return html[start : html.index("</section>", start)]


def without_sections(html, *section_ids):
    """The page with these sections cut out."""
    for section_id in section_ids:
        start = html.rindex("<section", 0, html.index(f'id="{section_id}"'))
        end = html.index("</section>", start) + len("</section>")
        html = html[:start] + html[end:]
    return html


def without_the_hat_naming_sections(html):
    """The page without the two sections that name a hat that is off shift."""
    return without_sections(html, "recent-steals", "record-holders")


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

    html = without_the_hat_naming_sections(page(client))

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


def test_recent_steals_and_record_holders_are_the_only_places_an_off_shift_hat_appears(
    client, store, schedule
):
    add_steal(store, "crown", "Ada", pacific("2020-01-01T10:10:00"))

    html = page(client)

    assert "Spiked crown" in html
    assert_no_hats(without_the_hat_naming_sections(html), {"crown"})


def test_shows_the_longest_holds_under_an_on_shift_leaderboard(client, store, schedule, clock):
    add_steal(store, "wizard", "Ada", pacific("2020-01-01T09:45:00"))
    add_steal(store, "wizard", "Bo", pacific("2020-01-01T10:25:00"))

    boards = section(page(client), "leaderboards")

    assert "Longest holds" in boards
    assert "40m" in boards  # Ada, 9:45 to 10:25
    assert "5m" in boards  # Bo, 10:25 to the 10:30 clock


def test_shows_record_holders_for_the_hats_that_are_not_on_shift(client, store, schedule):
    # Ada takes the crown off Bo before the 10:00 change, so Bo's hold covers
    # no shift change and the issue #3 bonus leaves Ada the only record holder.
    add_steal(store, "crown", "Bo", pacific("2020-01-01T09:00:00"))
    add_steal(store, "crown", "Ada", pacific("2020-01-01T09:30:00"))

    records = section(page(client), "record-holders")

    assert "Record holders" in records
    assert "Spiked crown" in records
    assert "Ada" in records  # Ada held the crown through the 10:00 change
    assert "Bo" not in records
    assert "Wizard hat" not in records  # the wizard is on shift
    assert "no steals yet" in records  # the other four hats


def test_record_holders_name_no_time_or_shift(client, store, schedule):
    add_steal(store, "crown", "Ada", pacific("2020-01-01T09:00:00"))

    records = section(page(client), "record-holders")

    for forbidden in ("AM", "PM", "2020-01-01T", "19:00"):
        assert forbidden not in records, forbidden


def test_hides_the_record_holders_section_when_no_hat_is_on_shift(client, schedule, clock):
    clock.set(pacific("2020-01-01T09:30:00"))

    html = page(client)

    assert "Record holders" not in html
    assert_no_hats(html)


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
    assert_no_hats(
        without_the_hat_naming_sections(html),
        {"wizard", "saucer", "fuzzy", "slouch", "crown"},
    )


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

    recent = section(page(client), "recent-steals")

    assert recent.count('class="steal"') == 12
    assert "Thief 00" not in recent
    assert recent.index("Thief 12") < recent.index("Thief 11")


def test_recent_steal_without_a_photo_shows_the_hat_art(client, store, schedule, photos):
    add_steal(store, "wizard", "Ada", pacific("2020-01-01T10:05:00"))
    with_photo = store.find_or_create_person("Grace")
    photo_id = photos.put(b"not really a jpeg")
    add_steal(store, "wizard", with_photo.name, pacific("2020-01-01T10:06:00"), photo_id)

    recent = section(page(client), "recent-steals")

    assert f'src="/photos/{photo_id}.jpg"' in recent
    assert 'src="/images/hat-tricks/wizard.svg"' in recent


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
    # The wizard is named under record holders, not as a hat on shift.
    assert "Wizard hat" not in without_the_hat_naming_sections(html)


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


def add_claim(store, steal_id, victim_id, status="pending"):
    return store.record_mid_selfie_claim(
        steal_id=steal_id,
        victim_person_id=victim_id,
        status=status,
        classifier_verdict="skipped",
        decided_by="gate",
        decided_at=pacific("2020-01-01T10:20:00"),
    )


def claim_against(store, victim_name="Grace", thief_name="Ada", hat_id="wizard", status="pending"):
    """A claim by the thief, on a steal of hat_id, against the victim."""
    victim = store.find_or_create_person(victim_name)
    thief = store.find_or_create_person(thief_name)
    store.record_steal(
        Steal(hat_id=hat_id, user_id=victim.id, stolen_at=pacific("2020-01-01T10:15:00")),
        recorded_by=victim_name,
    )
    steal_id = store.record_steal(
        Steal(hat_id=hat_id, user_id=thief.id, stolen_at=pacific("2020-01-01T10:20:00")),
        recorded_by=thief_name,
    )
    claim_id = add_claim(store, steal_id, victim.id, status=status)
    return claim_id, victim, thief


def as_victim(client, name="Grace"):
    client.set_cookie(NAME_COOKIE, name, domain="localhost")
    return client


def test_asks_the_victim_about_a_claim_against_them(client, store, schedule):
    claim_id, _victim, _thief = claim_against(store)

    banner = section(page(as_victim(client)), "mid-selfie-claims")

    assert "Did Ada take the Wizard hat while you were taking your selfie?" in banner
    assert f'action="/claims/{claim_id}/answer"' in banner
    assert 'value="yes"' in banner and 'value="no"' in banner


def test_asks_about_a_provisional_claim_too(client, store, schedule):
    claim_against(store, status="provisional")

    assert "while you were taking your selfie" in section(
        page(as_victim(client)), "mid-selfie-claims"
    )


def test_tells_no_other_visitor_that_a_claim_exists(client, store, schedule):
    claim_id, _victim, _thief = claim_against(store, hat_id="crown")

    for html in (page(client), page(as_victim(client, "Ada")), page(as_victim(client, "Nobody"))):
        assert "while you were taking your selfie" not in html
        assert claim_id not in html
        assert "/claims/" not in html


def test_says_nothing_about_a_settled_claim(client, store, schedule):
    for status in ("confirmed", "rejected", "rejected_gate"):
        claim_id, _victim, _thief = claim_against(store, status=status)
        html = page(as_victim(client))
        assert "while you were taking your selfie" not in html, status
        assert claim_id not in html, status


def overall_row(html, name):
    """One leaderboard row as one line of text: rank, name, steals, points."""
    boards = " ".join(section(html, "leaderboards").split())
    start = boards.index(f'board-name">{name}</td>')
    return boards[start : boards.index("</tr>", start)]


def test_a_counted_claim_adds_its_points_to_the_boards(client, store, schedule):
    claim_against(store, status="confirmed", hat_id="wizard")

    row = overall_row(page(client), "Ada")

    # Ada stole once (5 points) and the confirmed claim adds MID_SELFIE_POINTS.
    assert f">{5 + MID_SELFIE_POINTS}</td>" in row
    assert ">1</td>" in row  # still one steal


def test_an_unanswered_claim_adds_nothing(client, store, schedule):
    claim_against(store, status="pending", hat_id="wizard")

    boards = " ".join(section(page(client), "leaderboards").split())

    assert (
        'board-name">Ada</td> <td class="board-number">1</td> <td class="board-number">5</td>'
        in boards
    )
