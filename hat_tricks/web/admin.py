"""The admin tool: recording steals, the steal log, and the schedule editor.

Track D2 writes the routes. The blueprint exists so the app factory can
register it.
"""

from flask import Blueprint

bp = Blueprint("admin", __name__, url_prefix="/admin")
