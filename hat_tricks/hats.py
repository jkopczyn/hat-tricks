"""The hats of the Hat Tricks minigame.

Six hats are built in here: the physical hats the game started with. An admin
can add more while a game is running, and those are kept in the store. A
HatCatalog holds the list in play for one request, so the rest of the app
never has to know which hats are built in and which were added.
"""

import re
from dataclasses import dataclass
from functools import cached_property

# A hat id is a slug: the six built-in ids, or one made from an added hat's
# name by hat_id_from_name. It is not a closed set, so it is a plain str.
HatId = str

# The longest hat id, and the longest hat name the admin form accepts.
HAT_ID_MAX = 32
HAT_NAME_MAX = 60

ART_BASE = "/images/hat-tricks"
# Shown for a hat the catalog does not have, which can only happen if the hat
# list is read before a steal of a hat added since.
UNKNOWN_HAT_ART = f"{ART_BASE}/stack.svg"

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


def hat_for(hat_id: HatId, name: str, photo_id: str | None) -> Hat:
    """A hat from what the store keeps about it.

    A built-in hat has no photo id and uses the line art and photo that ship
    with the app. An added hat has one uploaded photo, which is both its card
    art and its photo.
    """
    if photo_id is None:
        return Hat(
            id=hat_id,
            name=name,
            art=f"{ART_BASE}/{hat_id}.svg",
            photo=f"{ART_BASE}/{hat_id}.jpg",
        )
    url = f"/photos/{photo_id}.jpg"
    return Hat(id=hat_id, name=name, art=url, photo=url)


HATS: tuple[Hat, ...] = tuple(hat_for(hat_id, _NAMES[hat_id], None) for hat_id in HAT_IDS)


@dataclass(frozen=True)
class HatCatalog:
    """The hats in play: the six built-ins first, then the hats added since."""

    hats: tuple[Hat, ...]

    @cached_property
    def _by_id(self) -> dict[HatId, Hat]:
        return {hat.id: hat for hat in self.hats}

    @cached_property
    def ids(self) -> tuple[HatId, ...]:
        return tuple(hat.id for hat in self.hats)

    def is_id(self, value: object) -> bool:
        """Whether this is the id of a hat in the catalog."""
        return isinstance(value, str) and value in self._by_id

    def hat(self, hat_id: HatId) -> Hat:
        """The hat with this id. Raises KeyError for an unknown id."""
        return self._by_id[hat_id]

    def display(self, hat_id: HatId) -> Hat:
        """The hat with this id, or a stand-in named after the id.

        A page showing a steal of a hat added after this catalog was read
        still renders. The alternative is a failed request.
        """
        found = self._by_id.get(hat_id)
        if found is not None:
            return found
        return Hat(id=hat_id, name=hat_id, art=UNKNOWN_HAT_ART, photo=None)


BUILTIN_CATALOG = HatCatalog(hats=HATS)

_NOT_SLUG = re.compile(r"[^a-z0-9]+")


def hat_id_from_name(name: str) -> str:
    """The id for a hat with this name: lower case, runs of other characters
    replaced by "-", cut to HAT_ID_MAX.

    Returns "" when the name has no letters or digits to build an id from.
    """
    slug = _NOT_SLUG.sub("-", name.casefold()).strip("-")
    return slug[:HAT_ID_MAX].strip("-")
