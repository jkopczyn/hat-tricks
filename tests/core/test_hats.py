"""Translated from port:src/lib/hats.test.ts."""

from hat_tricks.hats import HAT_IDS, HATS, hat_by_id, is_hat_id


def test_lists_the_six_hats_in_order_with_their_names() -> None:
    assert tuple(hat.id for hat in HATS) == HAT_IDS
    assert [hat.name for hat in HATS] == [
        "Wizard hat",
        "Alien saucer",
        "Sparkly fuzzy hat",
        "Satin slouch hat",
        "Pirate tricorn",
        "Spiked crown",
    ]


def test_points_each_hat_at_its_line_art_and_photo() -> None:
    for hat in HATS:
        assert hat.art == f"/images/hat-tricks/{hat.id}.svg"
        assert hat.photo == f"/images/hat-tricks/{hat.id}.jpg"


def test_recognises_hat_ids() -> None:
    for hat_id in HAT_IDS:
        assert is_hat_id(hat_id) is True
    assert is_hat_id("beanie") is False
    assert is_hat_id("") is False
    assert is_hat_id(42) is False
    assert is_hat_id(None) is False


def test_looks_a_hat_up_by_id() -> None:
    assert hat_by_id("crown").name == "Spiked crown"
