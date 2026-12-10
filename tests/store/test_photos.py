"""The two PhotoStore backends and the factory that picks between them.

The GCS backend is tested against a fake client defined here, so these tests
need no credentials and no network.
"""

from pathlib import Path

import pytest
from google.api_core.exceptions import NotFound

from hat_tricks.photos import open_photo_store
from hat_tricks.photos.disk import DiskPhotoStore
from hat_tricks.photos.gcs import GcsPhotoStore
from hat_tricks.photos.types import is_photo_id

JPEG = b"\xff\xd8\xff\xe0 not really a jpeg"
BAD_IDS = ["../x", "ABC", "0" * 31, "0" * 33, "", "0123456789abcdef0123456789abcdeg"]


class FakeBlob:
    def __init__(self, bucket: "FakeBucket", name: str) -> None:
        self.bucket = bucket
        self.name = name

    def upload_from_string(self, data: bytes, content_type: str | None = None) -> None:
        self.bucket.objects[self.name] = data
        self.bucket.content_types[self.name] = content_type

    def download_as_bytes(self) -> bytes:
        try:
            return self.bucket.objects[self.name]
        except KeyError:
            raise NotFound(self.name) from None

    def delete(self) -> None:
        try:
            del self.bucket.objects[self.name]
        except KeyError:
            raise NotFound(self.name) from None


class FakeBucket:
    def __init__(self, name: str) -> None:
        self.name = name
        self.objects: dict[str, bytes] = {}
        self.content_types: dict[str, str | None] = {}

    def blob(self, name: str) -> FakeBlob:
        return FakeBlob(self, name)


class FakeClient:
    def __init__(self) -> None:
        self.buckets: dict[str, FakeBucket] = {}

    def bucket(self, name: str) -> FakeBucket:
        return self.buckets.setdefault(name, FakeBucket(name))


def test_disk_round_trips_a_photo(tmp_path: Path) -> None:
    store = DiskPhotoStore(tmp_path)
    photo_id = store.put(JPEG)
    assert is_photo_id(photo_id)
    assert (tmp_path / f"{photo_id}.jpg").read_bytes() == JPEG
    assert store.get(photo_id) == JPEG
    store.delete(photo_id)
    assert store.get(photo_id) is None


def test_disk_returns_none_for_a_missing_photo(tmp_path: Path) -> None:
    assert DiskPhotoStore(tmp_path).get("0" * 32) is None


def test_disk_delete_ignores_a_missing_photo(tmp_path: Path) -> None:
    DiskPhotoStore(tmp_path).delete("0" * 32)


def test_disk_creates_its_directory(tmp_path: Path) -> None:
    root = tmp_path / "nested" / "photos"
    store = DiskPhotoStore(root)
    assert not root.exists()
    photo_id = store.put(JPEG)
    assert (root / f"{photo_id}.jpg").read_bytes() == JPEG
    assert list(root.iterdir()) == [root / f"{photo_id}.jpg"]


def test_disk_refuses_a_bad_id(tmp_path: Path) -> None:
    store = DiskPhotoStore(tmp_path)
    for bad in BAD_IDS:
        with pytest.raises(ValueError):
            store.get(bad)
        with pytest.raises(ValueError):
            store.delete(bad)


def test_gcs_round_trips_a_photo_under_the_photos_prefix() -> None:
    client = FakeClient()
    store = GcsPhotoStore("hat-tricks-photos", client=client)
    photo_id = store.put(JPEG)
    bucket = client.buckets["hat-tricks-photos"]
    assert bucket.objects == {f"photos/{photo_id}.jpg": JPEG}
    assert bucket.content_types[f"photos/{photo_id}.jpg"] == "image/jpeg"
    assert store.get(photo_id) == JPEG
    store.delete(photo_id)
    assert bucket.objects == {}


def test_gcs_handles_a_missing_photo() -> None:
    store = GcsPhotoStore("hat-tricks-photos", client=FakeClient())
    assert store.get("0" * 32) is None
    store.delete("0" * 32)


def test_gcs_refuses_a_bad_id() -> None:
    store = GcsPhotoStore("hat-tricks-photos", client=FakeClient())
    for bad in BAD_IDS:
        with pytest.raises(ValueError):
            store.get(bad)


def test_open_photo_store_picks_gcs_when_a_bucket_is_set() -> None:
    store = open_photo_store(photos_dir="./data/photos", bucket="hat-tricks-photos")
    assert isinstance(store, GcsPhotoStore)


def test_open_photo_store_defaults_to_disk(tmp_path: Path) -> None:
    store = open_photo_store(photos_dir=str(tmp_path / "photos"), bucket=None)
    assert isinstance(store, DiskPhotoStore)
    assert store.get("0" * 32) is None
