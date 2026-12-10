"""Opening the store.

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
    from hat_tricks.store import sql

    if database_url:
        engine = sql.create_postgres_engine(database_url)
    else:
        engine = sql.create_sqlite_engine(sqlite_path)
    sql.create_schema(engine)
    return sql.SqlHatStore(engine, schedule_override=schedule_override)
