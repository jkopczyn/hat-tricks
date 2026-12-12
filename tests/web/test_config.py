"""Settings read from the environment."""

import pytest

from hat_tricks.web.config import Settings

FULL_ENV = {
    "APP_ENV": "production",
    "SECRET_KEY": "sekrit",
    "HAT_TRICKS_ADMIN_TOKEN": "token",
    "DATABASE_URL": "postgresql+psycopg://user:pw@host/db",
    "HAT_TRICKS_DB": "/tmp/hat.db",
    "HAT_TRICKS_SCHEDULE": "[]",
    "HAT_TRICKS_PHOTOS_DIR": "/tmp/photos",
    "HAT_TRICKS_PHOTOS_BUCKET": "hat-photos",
    "HAT_TRICKS_DATA_BUCKET": "hat-data",
    "HAT_TRICKS_DATA_OBJECT": "event/hat-tricks.json",
}


def test_reads_every_variable():
    settings = Settings.from_env(FULL_ENV)
    assert settings.app_env == "production"
    assert settings.secret_key == "sekrit"
    assert settings.admin_token == "token"
    assert settings.database_url == "postgresql+psycopg://user:pw@host/db"
    assert settings.sqlite_path == "/tmp/hat.db"
    assert settings.schedule_override == "[]"
    assert settings.photos_dir == "/tmp/photos"
    assert settings.photos_bucket == "hat-photos"
    assert settings.data_bucket == "hat-data"
    assert settings.data_object == "event/hat-tricks.json"
    assert settings.max_photo_bytes == 10 * 1024 * 1024


def test_defaults_for_local_development():
    settings = Settings.from_env({})
    assert settings.app_env is None
    assert settings.admin_token is None
    assert settings.database_url is None
    assert settings.sqlite_path == "./data/hat-tricks.db"
    assert settings.schedule_override is None
    assert settings.photos_dir == "./data/photos"
    assert settings.photos_bucket is None
    assert settings.data_bucket is None
    assert settings.data_object == "hat-tricks.json"


def test_production_requires_a_secret_key():
    with pytest.raises(RuntimeError, match="SECRET_KEY"):
        Settings.from_env({"APP_ENV": "production"})


def test_development_makes_a_random_secret_key(caplog):
    first = Settings.from_env({})
    second = Settings.from_env({})
    assert first.secret_key
    assert first.secret_key != second.secret_key
    assert "SECRET_KEY" in caplog.text


@pytest.mark.parametrize(
    ("given", "expected"),
    [
        ("postgres://u:p@h/db", "postgresql+psycopg://u:p@h/db"),
        ("postgresql://u:p@h/db?sslmode=require", "postgresql+psycopg://u:p@h/db?sslmode=require"),
        ("postgresql+psycopg://u:p@h/db", "postgresql+psycopg://u:p@h/db"),
    ],
)
def test_rewrites_postgres_urls_for_psycopg(given, expected):
    assert Settings.from_env({"DATABASE_URL": given}).database_url == expected


def test_the_app_opens_the_store_with_the_data_bucket(monkeypatch, tmp_path):
    from hat_tricks.web import create_app
    from tests.fakes import MemoryHatStore, MemoryPhotoStore

    calls = []

    def fake_open_store(**kwargs):
        calls.append(kwargs)
        return MemoryHatStore()

    monkeypatch.setattr("hat_tricks.store.open_store", fake_open_store)
    settings = Settings.from_env(
        {"HAT_TRICKS_DATA_BUCKET": "hat-data", "HAT_TRICKS_DATA_OBJECT": "x.json"}
    )
    create_app(settings, photos=MemoryPhotoStore())
    assert calls[0]["data_bucket"] == "hat-data"
    assert calls[0]["data_object"] == "x.json"


def test_reads_the_anthropic_api_key():
    assert Settings.from_env({"ANTHROPIC_API_KEY": "sk-test"}).anthropic_api_key == "sk-test"
    assert Settings.from_env({}).anthropic_api_key is None


def test_the_app_has_no_classifier_without_an_api_key(tmp_path):
    from hat_tricks.web import create_app
    from hat_tricks.web.support import EXTENSION_KEY
    from tests.fakes import MemoryHatStore, MemoryPhotoStore

    app = create_app(
        Settings.from_env({"HAT_TRICKS_PHOTOS_DIR": str(tmp_path)}),
        store=MemoryHatStore(),
        photos=MemoryPhotoStore(),
    )
    assert app.extensions[EXTENSION_KEY].classifier is None


def test_the_app_builds_a_classifier_from_the_api_key(tmp_path):
    from hat_tricks.classifier import AnthropicSelfieClassifier
    from hat_tricks.web import create_app
    from hat_tricks.web.support import EXTENSION_KEY
    from tests.fakes import MemoryHatStore, MemoryPhotoStore

    app = create_app(
        Settings.from_env({"ANTHROPIC_API_KEY": "sk-test"}),
        store=MemoryHatStore(),
        photos=MemoryPhotoStore(),
    )
    assert isinstance(app.extensions[EXTENSION_KEY].classifier, AnthropicSelfieClassifier)
