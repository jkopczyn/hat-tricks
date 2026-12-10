"""The six physical hats of the Hat Tricks minigame.

Kept in one module so a database table can replace it later.
"""

from dataclasses import dataclass
from typing import Literal, TypeGuard

HatId = Literal["wizard", "saucer", "fuzzy", "slouch", "tricorn", "crown"]

HAT_IDS: tuple[HatId, ...] = ("wizard", "saucer", "fuzzy", "slouch", "tricorn", "crown")


@dataclass(frozen=True)
class Hat:
    id: HatId
    name: str
    art: str
    # A photo of the physical hat; the art stands in if a hat has none.
    photo: str | None


_NAMES: dict[HatId, str] = {
    "wizard": "Wizard hat",
    "saucer": "Alien saucer",
    "fuzzy": "Sparkly fuzzy hat",
    "slouch": "Satin slouch hat",
    "tricorn": "Pirate tricorn",
    "crown": "Spiked crown",
}

HATS: tuple[Hat, ...] = tuple(
    Hat(
        id=hat_id,
        name=_NAMES[hat_id],
        art=f"/images/hat-tricks/{hat_id}.svg",
        photo=f"/images/hat-tricks/{hat_id}.jpg",
    )
    for hat_id in HAT_IDS
)

_BY_ID: dict[HatId, Hat] = {hat.id: hat for hat in HATS}


def is_hat_id(value: object) -> TypeGuard[HatId]:
    return isinstance(value, str) and value in _BY_ID


def hat_by_id(hat_id: HatId) -> Hat:
    """The hat with this id. Raises KeyError for an unknown id."""
    return _BY_ID[hat_id]
