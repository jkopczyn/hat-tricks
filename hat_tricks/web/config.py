"""Everything the app reads from the environment.

The variables are listed in section 2 of docs/plans/2026-12-10-python-rewrite-plan.md
and in .env.example. HAT_TRICKS_DATA_BUCKET, HAT_TRICKS_DATA_OBJECT and
ANTHROPIC_API_KEY came later and are listed only in .env.example.
"""

import logging
import secrets
from collections.abc import Mapping
from dataclasses import dataclass

logger = logging.getLogger(__name__)

DEFAULT_SQLITE_PATH = "./data/hat-tricks.db"
DEFAULT_PHOTOS_DIR = "./data/photos"
DEFAULT_DATA_OBJECT = "hat-tricks.json"
MAX_PHOTO_BYTES = 10 * 1024 * 1024

_PSYCOPG = "postgresql+psycopg://"


def _text(environ: Mapping[str, str], name: str) -> str | None:
    """The variable's value, or None when it is unset or blank."""
    value = environ.get(name, "").strip()
    return value or None


def _psycopg_url(url: str) -> str:
    """The URL SQLAlchemy needs: the psycopg driver, with the rest untouched."""
    for prefix in ("postgres://", "postgresql://"):
        if url.startswith(prefix):
            return _PSYCOPG + url[len(prefix) :]
    return url


@dataclass(frozen=True)
class Settings:
    app_env: str | None
    secret_key: str
    admin_token: str | None
    database_url: str | None
    sqlite_path: str
    schedule_override: str | None
    photos_dir: str
    photos_bucket: str | None
    data_bucket: str | None = None
    data_object: str = DEFAULT_DATA_OBJECT
    anthropic_api_key: str | None = None
    max_photo_bytes: int = MAX_PHOTO_BYTES

    @property
    def is_production(self) -> bool:
        return self.app_env == "production"

    @classmethod
    def from_env(cls, environ: Mapping[str, str]) -> "Settings":
        app_env = _text(environ, "APP_ENV")
        secret_key = environ.get("SECRET_KEY", "").strip()
        if not secret_key:
            if app_env == "production":
                raise RuntimeError("SECRET_KEY must be set when APP_ENV is production")
            secret_key = secrets.token_hex(32)
            logger.warning(
                "SECRET_KEY is not set, so this process made a random one. "
                "Sessions end when it restarts."
            )
        database_url = _text(environ, "DATABASE_URL")
        return cls(
            app_env=app_env,
            secret_key=secret_key,
            admin_token=_text(environ, "HAT_TRICKS_ADMIN_TOKEN"),
            database_url=_psycopg_url(database_url) if database_url else None,
            sqlite_path=_text(environ, "HAT_TRICKS_DB") or DEFAULT_SQLITE_PATH,
            schedule_override=_text(environ, "HAT_TRICKS_SCHEDULE"),
            photos_dir=_text(environ, "HAT_TRICKS_PHOTOS_DIR") or DEFAULT_PHOTOS_DIR,
            photos_bucket=_text(environ, "HAT_TRICKS_PHOTOS_BUCKET"),
            data_bucket=_text(environ, "HAT_TRICKS_DATA_BUCKET"),
            data_object=_text(environ, "HAT_TRICKS_DATA_OBJECT") or DEFAULT_DATA_OBJECT,
            anthropic_api_key=_text(environ, "ANTHROPIC_API_KEY"),
        )
