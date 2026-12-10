"""The public page and the photos it shows.

The browser is given only the hats on shift now, the current shift's end and
the following shift's end. The schedule itself never reaches it.
"""

from flask import Blueprint

bp = Blueprint("public", __name__)
