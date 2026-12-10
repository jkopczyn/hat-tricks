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
