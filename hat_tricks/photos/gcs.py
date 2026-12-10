"""Photos in a Google Cloud Storage bucket, for the Cloud Run host.

The client is created on first use, so that constructing this store needs no
credentials. That keeps the import and the app factory testable.
"""

from typing import Any

from google.api_core.exceptions import NotFound

from hat_tricks.photos.types import PhotoStore, is_photo_id, new_photo_id

PREFIX = "photos/"


class GcsPhotoStore(PhotoStore):
    """Photos as objects named photos/<id>.jpg in one bucket."""

    def __init__(self, bucket: str, client: Any | None = None) -> None:
        self._bucket_name = bucket
        self._client = client

    def _blob(self, photo_id: str) -> Any:
        if not is_photo_id(photo_id):
            raise ValueError(f"not a photo id: {photo_id!r}")
        if self._client is None:
            from google.cloud import storage

            self._client = storage.Client()
        return self._client.bucket(self._bucket_name).blob(f"{PREFIX}{photo_id}.jpg")

    def put(self, jpeg: bytes) -> str:
        photo_id = new_photo_id()
        self._blob(photo_id).upload_from_string(jpeg, content_type="image/jpeg")
        return photo_id

    def get(self, photo_id: str) -> bytes | None:
        blob = self._blob(photo_id)
        try:
            return blob.download_as_bytes()
        except NotFound:
            return None

    def delete(self, photo_id: str) -> None:
        blob = self._blob(photo_id)
        try:
            blob.delete()
        except NotFound:
            return
