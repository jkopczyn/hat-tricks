"""The public page and the photos it shows.

The browser is given only the hats on shift now, the current shift's end and
the following shift's end. The schedule itself never reaches it.
"""

from collections.abc import Sequence
from datetime import datetime

from flask import Blueprint, Response, current_app, make_response, render_template, request

from hat_tricks.score import Bonus, Steal
from hat_tricks.store.types import StealLogRow, public_name
from hat_tricks.view import (
    HatTricksView,
    PreviewOverrides,
    build_hat_tricks_view,
    build_recent_steals,
    preview_overrides,
)
from hat_tricks.web.photos import photo_response
from hat_tricks.web.support import ext, hat_catalog

bp = Blueprint("public", __name__)


def _overrides() -> PreviewOverrides | None:
    """Preview overrides from the query string, off in production."""
    return preview_overrides(
        request.args.to_dict(flat=False), ext().settings.app_env, catalog=hat_catalog()
    )


def _preview_log(steals: Sequence[Steal], names: dict[str, str]) -> list[StealLogRow]:
    """Preview steals as log rows, newest first, so recent steals can be built."""
    rows = [
        StealLogRow(
            id=f"preview-{index}",
            hat_id=steal.hat_id,
            person_id=steal.user_id,
            thief=public_name(names.get(steal.user_id)),
            stolen_at=steal.stolen_at,
            recorded_by=None,
            photo_id=None,
        )
        for index, steal in enumerate(steals)
    ]
    rows.sort(key=lambda row: (row.stolen_at, row.id), reverse=True)
    return rows


def _refresh_at(view: HatTricksView) -> str | None:
    """The instant the page's content changes, for the clock script."""
    state = view.state
    if state.kind == "on":
        return state.ends_at
    if state.kind == "off":
        return state.next_starts_at
    return None


@bp.get("/")
def index() -> Response:
    hat_tricks = ext()
    overrides = _overrides()

    now: datetime = overrides.now if overrides and overrides.now else hat_tricks.clock()

    if overrides is not None:
        raw_schedule = overrides.raw_schedule
    else:
        raw_schedule = hat_tricks.store.load_schedule().raw

    bonuses: Sequence[Bonus] = ()
    if overrides is not None and overrides.data is not None:
        steals: Sequence[Steal] = overrides.data.steals
        names = dict(overrides.data.names)
        log = _preview_log(steals, names)
    else:
        loaded = hat_tricks.store.load_steals()
        steals, names = loaded.steals, dict(loaded.names)
        log = hat_tricks.store.list_steal_log()
        awarded = hat_tricks.store.list_bonuses()
        bonuses = [
            Bonus(user_id=row.person_id, points=row.points, awarded_at=row.awarded_at)
            for row in awarded
        ]
        # Someone whose only points are a bonus has no steal to take a name from.
        for row in awarded:
            names.setdefault(row.person_id, public_name(row.person))

    catalog = hat_catalog()
    view = build_hat_tricks_view(
        raw_schedule=raw_schedule,
        steals=steals,
        names=names,
        now=now,
        bonuses=bonuses,
        catalog=catalog,
        on_schedule_error=lambda error: current_app.logger.error("hat_schedule: %s", error),
    )

    html = render_template(
        "index.html",
        view=view,
        recent=build_recent_steals(log, now, catalog=catalog),
        refresh_at=_refresh_at(view),
    )
    response = make_response(html)
    response.headers["Cache-Control"] = "no-store"
    return response


@bp.get("/photos/<photo_id>.jpg")
def photo(photo_id: str) -> Response:
    return photo_response(ext().photos, photo_id)
