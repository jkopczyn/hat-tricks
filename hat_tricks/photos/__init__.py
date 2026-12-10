"""Opening the photo store.

The backend modules are imported inside the function so that importing
hat_tricks.photos.types does not pull in the Google Cloud Storage client.
"""

from hat_tricks.photos.types import PhotoStore


def open_photo_store(*, photos_dir: str, bucket: str | None) -> PhotoStore:
    """GCS when bucket is set, else a directory on disk."""
    if bucket:
        from hat_tricks.photos.gcs import GcsPhotoStore

        return GcsPhotoStore(bucket)
    from hat_tricks.photos.disk import DiskPhotoStore

    return DiskPhotoStore(photos_dir)
