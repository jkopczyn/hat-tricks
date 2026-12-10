"""Photos in a directory on disk, for local development and the VPS host."""

import os
import tempfile
from pathlib import Path

from hat_tricks.photos.types import PhotoStore, is_photo_id, new_photo_id


class DiskPhotoStore(PhotoStore):
    """Photos as <root>/<id>.jpg.

    A write goes to a temporary file in the same directory and is then moved
    into place, so a reader never sees a half-written photo.
    """

    def __init__(self, root: str | Path) -> None:
        self._root = Path(root)

    def _path(self, photo_id: str) -> Path:
        if not is_photo_id(photo_id):
            raise ValueError(f"not a photo id: {photo_id!r}")
        return self._root / f"{photo_id}.jpg"

    def put(self, jpeg: bytes) -> str:
        photo_id = new_photo_id()
        path = self._path(photo_id)
        self._root.mkdir(parents=True, exist_ok=True)
        handle, temporary = tempfile.mkstemp(dir=self._root, prefix=".tmp-", suffix=".jpg")
        try:
            with os.fdopen(handle, "wb") as file:
                file.write(jpeg)
            os.replace(temporary, path)
        except BaseException:
            Path(temporary).unlink(missing_ok=True)
            raise
        return photo_id

    def get(self, photo_id: str) -> bytes | None:
        try:
            return self._path(photo_id).read_bytes()
        except FileNotFoundError:
            return None

    def delete(self, photo_id: str) -> None:
        self._path(photo_id).unlink(missing_ok=True)
