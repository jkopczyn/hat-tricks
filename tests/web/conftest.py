"""Fixtures for the web tests: a configured app over the in-memory fakes."""

import hashlib
import io
import json
import random
from dataclasses import replace
from datetime import datetime

import pytest
from PIL import Image

from hat_tricks.web import create_app
from hat_tricks.web.config import Settings
from tests.fakes import MemoryHatStore, MemoryPhotoStore

ADMIN_TOKEN = "secret"

# The schedule from port:src/lib/view.test.ts, the behavior reference's fixture.
RAW_SCHEDULE = json.dumps(
    [
        {
            "start": "2020-01-01T10:00:00-08:00",
            "end": "2020-01-01T11:00:00-08:00",
            "hats": ["wizard"],
        },
        {
            "start": "2020-01-01T11:00:00-08:00",
            "end": "2020-01-01T12:00:00-08:00",
            "hats": ["crown", "fuzzy"],
        },
        {
            "start": "2020-01-01T12:00:00-08:00",
            "end": "2020-01-01T13:00:00-08:00",
            "hats": ["tricorn"],
        },
        {
            "start": "2020-01-01T13:00:00-08:00",
            "end": "2020-01-01T14:00:00-08:00",
            "hats": ["saucer"],
        },
    ]
)

# A schedule whose second shift has no hats, for the relaxation tests.
ZERO_HAT_SCHEDULE = json.dumps(
    [
        {
            "start": "2020-01-01T10:00:00-08:00",
            "end": "2020-01-01T11:00:00-08:00",
            "hats": ["wizard"],
        },
        {
            "start": "2020-01-01T11:00:00-08:00",
            "end": "2020-01-01T12:00:00-08:00",
            "hats": [],
        },
        {
            "start": "2020-01-01T12:00:00-08:00",
            "end": "2020-01-01T13:00:00-08:00",
            "hats": ["crown"],
        },
    ]
)


# A hat added while the game is running, and a schedule that puts it on shift
# for the first hour, in place of the wizard.
SOMBRERO_NAME = "Woven sombrero"
SOMBRERO_ID = "woven-sombrero"
SOMBRERO_PHOTO = "a" * 32

SOMBRERO_SCHEDULE = json.dumps(
    [
        {
            "start": "2020-01-01T10:00:00-08:00",
            "end": "2020-01-01T11:00:00-08:00",
            "hats": [SOMBRERO_ID],
        },
        {
            "start": "2020-01-01T11:00:00-08:00",
            "end": "2020-01-01T12:00:00-08:00",
            "hats": ["crown"],
        },
    ]
)


def pacific(iso: str) -> datetime:
    """An instant written as Pacific standard time, as the TS tests write them."""
    return datetime.fromisoformat(f"{iso}-08:00")


class FakeClock:
    """The app's clock, movable by the test that holds it."""

    def __init__(self, now: datetime) -> None:
        self.now = now

    def __call__(self) -> datetime:
        return self.now

    def set(self, now: datetime) -> None:
        self.now = now


@pytest.fixture
def settings(tmp_path):
    return Settings(
        app_env=None,
        secret_key="test-secret-key",
        admin_token=ADMIN_TOKEN,
        database_url=None,
        sqlite_path=str(tmp_path / "hat-tricks.db"),
        schedule_override=None,
        photos_dir=str(tmp_path / "photos"),
        photos_bucket=None,
    )


@pytest.fixture
def clock():
    return FakeClock(pacific("2020-01-01T10:30:00"))


@pytest.fixture
def store(clock):
    return MemoryHatStore(clock=clock)


@pytest.fixture
def photos():
    return MemoryPhotoStore()


@pytest.fixture
def app(settings, store, photos, clock):
    app = create_app(settings, store=store, photos=photos, clock=clock)
    app.config["TESTING"] = True
    return app


@pytest.fixture
def client(app):
    return app.test_client()


@pytest.fixture
def admin_client(app):
    client = app.test_client()
    with client.session_transaction() as session:
        session["admin"] = hashlib.sha256(ADMIN_TOKEN.encode()).hexdigest()
    return client


@pytest.fixture
def sombrero(store):
    """A hat added mid-game, already in the store."""
    return store.add_hat(SOMBRERO_NAME, SOMBRERO_PHOTO)


@pytest.fixture
def schedule(store):
    """Put the reference schedule in the store and return its JSON."""
    assert store.save_schedule(RAW_SCHEDULE, 0, "admin")
    return RAW_SCHEDULE


@pytest.fixture
def production_app(settings, store, photos, clock):
    """The same app with APP_ENV=production, for the preview-override tests."""
    app = create_app(
        replace(settings, app_env="production"), store=store, photos=photos, clock=clock
    )
    app.config["TESTING"] = True
    return app


_TILE = 96


def _noisy_image(size: tuple[int, int], mode: str) -> Image.Image:
    """An image with enough detail that JPEG quality changes its size.

    A small deterministic noise tile scaled up with nearest-neighbour: the hard
    edges give the encoder real work without a pixel loop over megapixels.
    """
    rng = random.Random(20201)
    raw = bytes(rng.randrange(256) for _ in range(_TILE * _TILE * 3))
    tile = Image.frombytes("RGB", (_TILE, _TILE), raw)
    image = tile.resize(size, Image.Resampling.NEAREST)
    if mode == "RGB":
        return image
    if mode == "RGBA":
        alpha = Image.linear_gradient("L").resize(size, Image.Resampling.BILINEAR)
        image = image.convert("RGBA")
        image.putalpha(alpha)
        return image
    return image.convert(mode)


@pytest.fixture
def jpeg_bytes():
    """A photo as a phone would upload it, with the EXIF tags a test asks for."""

    def build(
        size: tuple[int, int] = (3000, 2000),
        orientation: int | None = None,
        gps: bool = False,
        mode: str = "RGB",
        fmt: str = "JPEG",
        quality: int = 95,
    ) -> bytes:
        image = _noisy_image(size, mode)
        exif = Image.Exif()
        if orientation is not None:
            exif[0x0112] = orientation
        if gps:
            gps_ifd = exif.get_ifd(0x8825)
            gps_ifd[1] = "N"
            gps_ifd[2] = (37.0, 46.0, 30.0)
            gps_ifd[3] = "W"
            gps_ifd[4] = (122.0, 24.0, 0.0)
        out = io.BytesIO()
        kwargs: dict[str, object] = {}
        if fmt == "JPEG":
            kwargs["quality"] = quality
        if orientation is not None or gps:
            kwargs["exif"] = exif
        image.save(out, format=fmt, **kwargs)
        return out.getvalue()

    return build
