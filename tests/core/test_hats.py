"""The built-in hats, the catalog that holds them, and hat ids.

Translated from port:src/lib/hats.test.ts, then extended for the hats an
admin adds while a game is running.
"""

from hat_tricks.hats import (
    BUILTIN_CATALOG,
    HAT_ID_MAX,
    HAT_IDS,
    HATS,
    UNKNOWN_HAT_ART,
    HatCatalog,
    hat_for,
    hat_id_from_name,
)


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


def test_the_builtin_catalog_holds_the_six_hats() -> None:
    assert BUILTIN_CATALOG.ids == HAT_IDS
    for hat_id in HAT_IDS:
        assert BUILTIN_CATALOG.is_id(hat_id) is True
    assert BUILTIN_CATALOG.is_id("beanie") is False
    assert BUILTIN_CATALOG.is_id("") is False
    assert BUILTIN_CATALOG.is_id(42) is False
    assert BUILTIN_CATALOG.is_id(None) is False
    assert BUILTIN_CATALOG.hat("crown").name == "Spiked crown"


def test_a_catalog_can_hold_an_added_hat() -> None:
    sombrero = hat_for("sombrero", "Woven sombrero", "a" * 32)
    catalog = HatCatalog(hats=(*HATS, sombrero))
    assert catalog.ids == (*HAT_IDS, "sombrero")
    assert catalog.is_id("sombrero") is True
    assert catalog.hat("sombrero") == sombrero


def test_an_added_hat_uses_its_photo_as_both_art_and_photo() -> None:
    photo_id = "b" * 32
    hat = hat_for("sombrero", "Woven sombrero", photo_id)
    assert hat.art == f"/photos/{photo_id}.jpg"
    assert hat.photo == f"/photos/{photo_id}.jpg"


def test_a_builtin_hat_built_from_its_id_keeps_the_line_art() -> None:
    assert hat_for("crown", "Spiked crown", None) == BUILTIN_CATALOG.hat("crown")


def test_display_names_a_hat_the_catalog_does_not_have_after_its_id() -> None:
    stand_in = BUILTIN_CATALOG.display("beanie")
    assert stand_in.name == "beanie"
    assert stand_in.art == UNKNOWN_HAT_ART
    assert stand_in.photo is None
    assert BUILTIN_CATALOG.display("crown") == BUILTIN_CATALOG.hat("crown")


def test_makes_a_hat_id_from_a_name() -> None:
    assert hat_id_from_name("Woven sombrero") == "woven-sombrero"
    assert hat_id_from_name("  The   GM's  Fez!  ") == "the-gm-s-fez"
    assert hat_id_from_name("Hat 2") == "hat-2"
    assert hat_id_from_name("!!!") == ""
    assert hat_id_from_name("") == ""


def test_cuts_a_long_name_down_to_the_id_limit() -> None:
    hat_id = hat_id_from_name("x" * (HAT_ID_MAX + 10))
    assert hat_id == "x" * HAT_ID_MAX
    assert hat_id_from_name("x" * HAT_ID_MAX + " y") == "x" * HAT_ID_MAX
