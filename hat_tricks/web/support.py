"""What the blueprints need from the application: the stores, clock and settings.

create_app puts one HatTricks in app.extensions["hat_tricks"]; every view reads
it through ext().
"""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime

from flask import current_app, request

from hat_tricks.classifier import SelfieClassifier
from hat_tricks.hats import HatId
from hat_tricks.photos.types import PhotoStore
from hat_tricks.schedule import Schedule, parse_schedule, stealable_hats
from hat_tricks.store.types import HatStore, name_key
from hat_tricks.web.config import Settings

EXTENSION_KEY = "hat_tricks"

# The report form writes the reporter's name here, and the public page reads it
# to tell whether this phone belongs to the victim of a mid-selfie claim.
NAME_COOKIE = "hat_tricks_name"


@dataclass(frozen=True)
class HatTricks:
    store: HatStore
    photos: PhotoStore
    clock: Callable[[], datetime]
    settings: Settings
    classifier: SelfieClassifier | None = None


def ext() -> HatTricks:
    return current_app.extensions[EXTENSION_KEY]


def raw_schedule() -> str | None:
    """The schedule JSON in force: the override, or whatever is stored."""
    hat_tricks = ext()
    if hat_tricks.settings.schedule_override is not None:
        return hat_tricks.settings.schedule_override
    return hat_tricks.store.load_schedule().raw


def current_schedule() -> Schedule:
    """The schedule in force, or an empty one when it cannot be read.

    A store that is down and a schedule that does not parse both leave the game
    with no shifts, which is the state the public page already renders. The
    failure is logged.
    """
    try:
        return parse_schedule(raw_schedule())
    except Exception as error:  # noqa: BLE001 - any failure means "no schedule"
        current_app.logger.error("hat_schedule: %s", error)
        return ()


def on_shift_now(at: datetime) -> tuple[HatId, ...]:
    """The hats that can be stolen at this instant, for the report forms."""
    try:
        return stealable_hats(current_schedule(), at)
    except Exception as error:  # noqa: BLE001 - the form still has to render
        current_app.logger.error("hat_schedule: %s", error)
        return ()


def viewer_person_id() -> str | None:
    """The person whose name this phone's report cookie holds, when we know them.

    A phone with no cookie, or a name no player has, is just a visitor.
    """
    name = request.cookies.get(NAME_COOKIE, "")
    key = name_key(name)
    if not key:
        return None
    try:
        people = ext().store.list_people()
    except Exception as error:  # noqa: BLE001 - the page still has to render
        current_app.logger.error("list_people: %s", error)
        return None
    return next((person.id for person in people if name_key(person.name) == key), None)
