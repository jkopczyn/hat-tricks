"""The public page and the photos it shows.

The browser is given only the hats on shift now, the current shift's end and
the following shift's end. The schedule itself never reaches it.

One visitor sees a little more: the phone whose report cookie names the victim
of an unanswered mid-selfie claim is asked about that claim, and nobody else
is told it exists.
"""

from collections.abc import Sequence
from datetime import datetime

from flask import Blueprint, Response, current_app, make_response, render_template, request

from hat_tricks.score import Steal
from hat_tricks.store.types import StealLogRow, public_name
from hat_tricks.view import (
    HatTricksView,
    MidSelfieBanner,
    PreviewOverrides,
    build_hat_tricks_view,
    build_mid_selfie_banners,
    build_recent_steals,
    mid_selfie_scores,
    preview_overrides,
)
from hat_tricks.web.photos import photo_response
from hat_tricks.web.support import ext, viewer_person_id

bp = Blueprint("public", __name__)


def _overrides() -> PreviewOverrides | None:
    """Preview overrides from the query string, off in production."""
    return preview_overrides(request.args.to_dict(flat=False), ext().settings.app_env)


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

    banners: tuple[MidSelfieBanner, ...] = ()
    if overrides is not None and overrides.data is not None:
        # Preview steals are made up, so there are no claims to score or ask about.
        steals: Sequence[Steal] = overrides.data.steals
        names = dict(overrides.data.names)
        log = _preview_log(steals, names)
        claims = ()
    else:
        loaded = hat_tricks.store.load_steals()
        steals, names = loaded.steals, loaded.names
        log = hat_tricks.store.list_steal_log()
        stored_claims = hat_tricks.store.list_mid_selfie_claims()
        claims = mid_selfie_scores(stored_claims, log)
        banners = build_mid_selfie_banners(stored_claims, log, viewer_person_id())

    view = build_hat_tricks_view(
        raw_schedule=raw_schedule,
        steals=steals,
        names=names,
        now=now,
        claims=claims,
        on_schedule_error=lambda error: current_app.logger.error("hat_schedule: %s", error),
    )

    html = render_template(
        "index.html",
        view=view,
        recent=build_recent_steals(log, now),
        refresh_at=_refresh_at(view),
        claim_banners=banners,
    )
    response = make_response(html)
    response.headers["Cache-Control"] = "no-store"
    return response


@bp.get("/photos/<photo_id>.jpg")
def photo(photo_id: str) -> Response:
    return photo_response(ext().photos, photo_id)
