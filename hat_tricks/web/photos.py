"""Serving stored photos through the app, whichever backend holds them."""

from flask import Response, abort

from hat_tricks.photos.types import PhotoStore, is_photo_id

# A photo is written once under a new id, so it can be cached forever.
CACHE_CONTROL = "public, max-age=31536000, immutable"


def photo_response(photos: PhotoStore, photo_id: str) -> Response:
    """The JPEG bytes for this id, or a 404 when the id is unknown or malformed."""
    if not is_photo_id(photo_id):
        abort(404)
    jpeg = photos.get(photo_id)
    if jpeg is None:
        abort(404)
    response = Response(jpeg, mimetype="image/jpeg")
    response.headers["Cache-Control"] = CACHE_CONTROL
    return response
