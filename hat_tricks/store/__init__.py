"""Opening the store. Track C writes the body.

The backend modules are imported inside the function so that importing
hat_tricks.store.types does not pull in SQLAlchemy engines.
"""

from hat_tricks.store.types import HatStore


def open_store(
    *, database_url: str | None, sqlite_path: str, schedule_override: str | None
) -> HatStore:
    """Postgres when database_url is set, else SQLite at sqlite_path.

    The SQLite parent directory is created. The schema is created if missing.
    """
    raise NotImplementedError
