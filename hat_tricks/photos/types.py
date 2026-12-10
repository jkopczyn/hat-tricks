"""Where the self-report photos are kept.

Two backends implement PhotoStore: a directory on disk and a Google Cloud
Storage bucket. Every backend raises ValueError for an id that fails
is_photo_id, so a photo id from a URL can never reach the backend as a path.
"""

import re
import uuid
from typing import Protocol

PHOTO_ID_PATTERN = re.compile(r"[0-9a-f]{32}")


def new_photo_id() -> str:
    return uuid.uuid4().hex


def is_photo_id(value: str) -> bool:
    return PHOTO_ID_PATTERN.fullmatch(value) is not None


class PhotoStore(Protocol):
    def put(self, jpeg: bytes) -> str:
        """Store the bytes and return a new photo id."""
        ...

    def get(self, photo_id: str) -> bytes | None:
        """The stored bytes, or None when there is no such photo."""
        ...

    def delete(self, photo_id: str) -> None:
        """Remove the photo. No error when it is absent."""
        ...
