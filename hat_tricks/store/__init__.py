"""Opening the store.

The backend modules are imported inside the function so that importing
hat_tricks.store.types does not pull in SQLAlchemy engines or the GCS client.
"""

from hat_tricks.store.types import HatStore


def open_store(
    *,
    database_url: str | None,
    sqlite_path: str,
    schedule_override: str | None,
    data_bucket: str | None = None,
    data_object: str | None = None,
) -> HatStore:
    """Postgres when database_url is set, else one JSON object in GCS when
    data_bucket is set, else SQLite at sqlite_path.

    data_object names the GCS object; None means gcs_json.DEFAULT_OBJECT.

    For SQLite the parent directory is created. For SQL the schema is created
    if missing. The GCS store touches nothing until its first read or write.
    """
    if not database_url and data_bucket:
        from hat_tricks.store.gcs_json import GcsJsonHatStore

        if data_object:
            return GcsJsonHatStore(data_bucket, data_object, schedule_override=schedule_override)
        return GcsJsonHatStore(data_bucket, schedule_override=schedule_override)

    from hat_tricks.store import sql

    if database_url:
        engine = sql.create_postgres_engine(database_url)
    else:
        engine = sql.create_sqlite_engine(sqlite_path)
    sql.create_schema(engine)
    return sql.SqlHatStore(engine, schedule_override=schedule_override)
