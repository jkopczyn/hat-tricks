"""The package imports and ships the static files the pages need."""

from importlib import resources


def test_the_package_imports() -> None:
    import hat_tricks

    assert hat_tricks.__doc__


def test_ships_the_hat_art_and_photos() -> None:
    images = resources.files("hat_tricks") / "static" / "images" / "hat-tricks"
    names = sorted(entry.name for entry in images.iterdir())
    assert names == [
        "crown.jpg",
        "crown.svg",
        "fuzzy.jpg",
        "fuzzy.svg",
        "saucer.jpg",
        "saucer.svg",
        "slouch.jpg",
        "slouch.svg",
        "stack.svg",
        "tricorn.jpg",
        "tricorn.svg",
        "wizard.jpg",
        "wizard.svg",
    ]


def test_ships_the_four_font_families() -> None:
    fonts = resources.files("hat_tricks") / "static" / "fonts"
    names = sorted(entry.name for entry in fonts.iterdir())
    assert names == [
        "BebasNeue-400.woff2",
        "Roboto-500-700.woff2",
        "SpaceGrotesk-300-700.woff2",
        "SpaceMono-400.woff2",
        "SpaceMono-700.woff2",
    ]
