"""The public page and the photos it shows.

The browser is given only the hats on shift now, the current shift's end and
the following shift's end. The schedule itself never reaches it.
"""

from flask import Blueprint, Response

from hat_tricks.web.photos import photo_response
from hat_tricks.web.support import ext

bp = Blueprint("public", __name__)


@bp.get("/photos/<photo_id>.jpg")
def photo(photo_id: str) -> Response:
    return photo_response(ext().photos, photo_id)
