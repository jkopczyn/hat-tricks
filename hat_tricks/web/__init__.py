"""The Flask application.

Gunicorn runs "hat_tricks.web:create_app()". The blueprints are public (the
page and the photos), report (the self-report form), claims (the victim's
answer to a mid-selfie claim) and admin.
"""

import os
from collections.abc import Callable
from datetime import datetime, timedelta
from pathlib import Path

from flask import Flask, send_from_directory

from hat_tricks.classifier import SelfieClassifier, open_classifier
from hat_tricks.photos.types import PhotoStore
from hat_tricks.store.types import HatStore
from hat_tricks.timeutil import utc_now
from hat_tricks.web.config import Settings
from hat_tricks.web.support import EXTENSION_KEY, HatTricks

STATIC_DIR = Path(__file__).resolve().parent.parent / "static"
IMAGES_DIR = STATIC_DIR / "images"
SESSION_LIFETIME = timedelta(days=14)
# Room above the photo limit for the rest of the multipart body.
REQUEST_HEADROOM = 256 * 1024
YEAR_SECONDS = 365 * 24 * 60 * 60


def create_app(
    settings: Settings | None = None,
    *,
    store: HatStore | None = None,
    photos: PhotoStore | None = None,
    clock: Callable[[], datetime] = utc_now,
    classifier: SelfieClassifier | None = None,
) -> Flask:
    if settings is None:
        settings = Settings.from_env(os.environ)

    app = Flask(
        __name__,
        static_folder=str(STATIC_DIR),
        static_url_path="/static",
    )
    app.config.update(
        SECRET_KEY=settings.secret_key,
        MAX_CONTENT_LENGTH=settings.max_photo_bytes + REQUEST_HEADROOM,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=settings.is_production,
        PERMANENT_SESSION_LIFETIME=SESSION_LIFETIME,
    )

    if store is None:
        from hat_tricks.store import open_store

        store = open_store(
            database_url=settings.database_url,
            sqlite_path=settings.sqlite_path,
            schedule_override=settings.schedule_override,
            data_bucket=settings.data_bucket,
            data_object=settings.data_object,
        )
    if photos is None:
        from hat_tricks.photos import open_photo_store

        photos = open_photo_store(photos_dir=settings.photos_dir, bucket=settings.photos_bucket)

    if classifier is None:
        classifier = open_classifier(settings.anthropic_api_key)

    app.extensions[EXTENSION_KEY] = HatTricks(
        store=store, photos=photos, clock=clock, settings=settings, classifier=classifier
    )

    from hat_tricks.web import admin, claims, public, report

    app.register_blueprint(public.bp)
    app.register_blueprint(report.bp)
    app.register_blueprint(claims.bp)
    app.extensions[report.LIMIT_KEY] = report.ReportLimit()
    app.register_blueprint(admin.bp)

    app.register_error_handler(413, report.too_large)

    # The hat art kept its Next.js URLs, so /images/hat-tricks/<id>.svg still works.
    @app.get("/images/<path:filename>")
    def images(filename: str):
        return send_from_directory(IMAGES_DIR, filename, max_age=YEAR_SECONDS)

    return app
