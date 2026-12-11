"""The admin tool: signing in, recording steals, the steal log, the schedule.

Access is a shared token (see auth.py). A GET without it goes to the sign-in
page; a POST without it writes nothing and says so.
"""

import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from functools import wraps
from typing import Any

from flask import (
    Blueprint,
    Response,
    current_app,
    flash,
    make_response,
    redirect,
    render_template,
    request,
)

from hat_tricks.fmt import format_shift_time
from hat_tricks.hats import Hat
from hat_tricks.schedule import (
    DraftRow,
    Schedule,
    ScheduleDraft,
    ScheduleParseError,
    add_shift,
    draft_from_schedule,
    draft_to_json,
    is_off_shift,
    parse_schedule,
)
from hat_tricks.score import Steal
from hat_tricks.store.types import NAME_MAX, StealLogRow, normalize_name
from hat_tricks.timeutil import from_pacific_wall
from hat_tricks.web.auth import ADMIN_NAME, EXPIRED, is_admin, sign_in, sign_out, token_matches
from hat_tricks.web.support import (
    current_schedule,
    ext,
    hat_catalog,
    on_shift_now,
    raw_schedule,
)

# Full paths, so the index is /admin and not /admin/.
bp = Blueprint("admin", __name__)

ADMIN_PAGE = "/admin"
SIGN_IN_PAGE = "/admin/sign-in"
PUBLIC_PAGE = "/"

CLOSED = "The admin tool is closed: HAT_TRICKS_ADMIN_TOKEN is not set."
WRONG_TOKEN = "That's not the admin token."

PICK_A_HAT = "Pick which hat was stolen."
PICK_A_THIEF = "Pick who stole it."
NAME_TOO_LONG = f"Names can be at most {NAME_MAX} characters."
BAD_TIME = "That time isn't valid."
FUTURE_TIME = "That time is in the future."
STEAL_GONE = "That steal is gone."
DELETED = "Deleted"

SCHEDULE_SAVED = "Schedule saved."
SCHEDULE_UNREADABLE_FORM = "That schedule couldn't be read. Reload and try again."
SCHEDULE_REFUSED = (
    "The schedule couldn't be saved: either someone else changed it since you "
    "opened this page, or it is set from outside the app. Reload to see the "
    "current one."
)
SCHEDULE_UNREADABLE_STORED = (
    "The saved schedule can't be read, so the public page is treating it as "
    "empty. Saving here replaces it."
)
SCHEDULE_FROM_ENV = "The schedule is set by HAT_TRICKS_SCHEDULE and can't be edited here."

# A little slack for a phone whose clock runs ahead of the server's.
FUTURE_SLACK = timedelta(seconds=60)
STEAL_ID_PATTERN = re.compile(r"[0-9a-f-]{36}", re.IGNORECASE)


@dataclass(frozen=True)
class Entered:
    """What the admin typed into the record form, so an error page can give it back."""

    hat: str = ""
    thief: str = ""
    stolen_at: str = ""


@dataclass(frozen=True)
class HatChoice:
    hat: Hat
    on_shift: bool


@dataclass(frozen=True)
class EditorRow:
    """One shift in the editor: a Pacific start, the hats, and the null-shift box.

    The box is not part of a ScheduleDraft. It is here so an admin who forgot
    to pick hats gets an error instead of a shift nobody can steal from.
    """

    start: str
    hats: tuple[str, ...]
    no_hats: bool


@dataclass(frozen=True)
class Editor:
    rows: tuple[EditorRow, ...]
    end: str
    version: int
    read_only: bool = False
    unreadable: bool = False
    error: str | None = None


@dataclass(frozen=True)
class ReadOnlyShift:
    """A shift as the editor shows it when HAT_TRICKS_SCHEDULE sets the schedule."""

    label: str
    hats: str


@dataclass(frozen=True)
class LogEntry:
    """One row of the steal log, as the page shows it."""

    id: str
    hat: Hat
    thief: str
    at_label: str
    recorded_by: str | None
    photo_url: str | None
    off_shift: bool


def require_admin(view: Callable[..., Response]) -> Callable[..., Response]:
    """Let signed-in requests through; send everyone else to the sign-in page."""

    @wraps(view)
    def guarded(*args: Any, **kwargs: Any) -> Response:
        if is_admin():
            return view(*args, **kwargs)
        if request.method != "GET":
            flash(EXPIRED)
            return make_response(redirect(SIGN_IN_PAGE, code=303))
        return make_response(redirect(SIGN_IN_PAGE))

    return guarded


def _sign_in_page(error: str | None = None, status: int = 200) -> Response:
    token_set = bool(ext().settings.admin_token)
    html = render_template(
        "admin/sign-in.html",
        token_set=token_set,
        closed=CLOSED,
        error=error,
    )
    return make_response(html, status)


@bp.get("/admin/sign-in")
def sign_in_form() -> Response:
    return _sign_in_page()


@bp.post("/admin/sign-in")
def sign_in_submit() -> Response:
    if not ext().settings.admin_token:
        return _sign_in_page(status=403)
    token = request.form.get("token", "")
    if not token_matches(token, ext().settings.admin_token):
        return _sign_in_page(WRONG_TOKEN, 400)
    sign_in(token)
    return make_response(redirect(ADMIN_PAGE, code=303))


@bp.post("/admin/sign-out")
def sign_out_submit() -> Response:
    sign_out()
    return make_response(redirect(PUBLIC_PAGE, code=303))


def _hat_choices(at: datetime) -> list[HatChoice]:
    """Every hat in play, in catalog order, the ones on shift now marked."""
    on_shift = on_shift_now(at)
    return [HatChoice(hat=hat, on_shift=hat.id in on_shift) for hat in hat_catalog().hats]


def _log_entries(rows: list[StealLogRow]) -> list[LogEntry]:
    """The steal log, with the off-shift flag worked out against the schedule now.

    The flag is not stored, so editing the schedule changes which steals carry
    it. A schedule that cannot be read counts as empty.
    """
    schedule = current_schedule()
    catalog = hat_catalog()
    return [
        LogEntry(
            id=row.id,
            hat=catalog.display(row.hat_id),
            thief=row.thief,
            at_label=format_shift_time(row.stolen_at),
            recorded_by=row.recorded_by,
            photo_url=f"/photos/{row.photo_id}.jpg" if row.photo_id else None,
            off_shift=is_off_shift(schedule, row.hat_id, row.stolen_at),
        )
        for row in rows
    ]


def _stored_schedule() -> tuple[Schedule, int, bool]:
    """The schedule the editor opens on, its version, and whether it was readable.

    An override has no version and can never be saved over, so it reports 0.
    """
    hat_tricks = ext()
    override = hat_tricks.settings.schedule_override
    version = 0
    raw = override
    if override is None:
        try:
            stored = hat_tricks.store.load_schedule()
        except Exception as error:  # noqa: BLE001 - the page still has to render
            current_app.logger.error("hat_schedule: %s", error)
            return (), 0, True
        raw, version = stored.raw, stored.version
    try:
        return parse_schedule(raw, hat_catalog()), version, False
    except Exception as error:  # noqa: BLE001 - an unreadable schedule is editable
        current_app.logger.error("hat_schedule: %s", error)
        return (), version, True


def _stored_editor() -> Editor:
    schedule, version, unreadable = _stored_schedule()
    draft = draft_from_schedule(schedule)
    return Editor(
        rows=tuple(
            EditorRow(start=row.start, hats=tuple(row.hats), no_hats=not row.hats)
            for row in draft.rows
        ),
        end=draft.end,
        version=version,
        read_only=ext().settings.schedule_override is not None,
        unreadable=unreadable,
    )


def _read_only_shifts(schedule: Schedule) -> list[ReadOnlyShift]:
    catalog = hat_catalog()
    return [
        ReadOnlyShift(
            label=f"{format_shift_time(shift.start)} to {format_shift_time(shift.end)}",
            hats=", ".join(catalog.display(hat_id).name for hat_id in shift.hats) or "No hats",
        )
        for shift in schedule
    ]


def _admin_page(
    *,
    entered: Entered | None = None,
    record_error: str | None = None,
    editor: Editor | None = None,
    status: int = 200,
) -> Response:
    hat_tricks = ext()
    log = hat_tricks.store.list_steal_log()
    if editor is None:
        editor = _stored_editor()
    html = render_template(
        "admin/index.html",
        choices=_hat_choices(hat_tricks.clock()),
        entered=entered or Entered(),
        record_error=record_error,
        people=hat_tricks.store.list_people(),
        name_max=NAME_MAX,
        log=_log_entries(log),
        steal_count=len(log),
        editor=editor,
        hats=hat_catalog().hats,
        read_only_shifts=_read_only_shifts(_stored_schedule()[0]) if editor.read_only else [],
        env_note=SCHEDULE_FROM_ENV,
    )
    return make_response(html, status)


@bp.get("/admin")
@require_admin
def index() -> Response:
    return _admin_page()


def _off_shift_warning(hat: Hat, stolen_at: datetime) -> str | None:
    """The warning for a steal of a hat that was not on shift, if we can tell.

    A schedule we cannot read or load is no reason to doubt the steal, so the
    failure is logged and no warning is shown.
    """
    try:
        schedule = parse_schedule(raw_schedule(), hat_catalog())
    except Exception as error:  # noqa: BLE001 - the steal is recorded either way
        current_app.logger.error("hat_schedule: %s", error)
        return None
    if not is_off_shift(schedule, hat.id, stolen_at):
        return None
    return f"The {hat.name} wasn't on shift at that time. Delete this steal if that's a mistake."


def _entered_time(wall: str, now: datetime) -> tuple[datetime | None, str | None]:
    """The instant the admin meant, or an error message."""
    if not wall:
        return now, None
    stolen_at = from_pacific_wall(wall)
    if stolen_at is None:
        return None, BAD_TIME
    if stolen_at > now + FUTURE_SLACK:
        return None, FUTURE_TIME
    return stolen_at, None


@bp.post("/admin/steals")
@require_admin
def record_steal() -> Response:
    hat_tricks = ext()
    hat_value = request.form.get("hat", "").strip()
    thief_value = request.form.get("thief", "")
    wall = request.form.get("stolen_at", "").strip()
    entered = Entered(hat=hat_value, thief=thief_value, stolen_at=wall)

    catalog = hat_catalog()
    if not catalog.is_id(hat_value):
        return _admin_page(entered=entered, record_error=PICK_A_HAT, status=400)
    hat = catalog.hat(hat_value)

    thief = normalize_name(thief_value)
    if not thief:
        return _admin_page(entered=entered, record_error=PICK_A_THIEF, status=400)
    if len(thief) > NAME_MAX:
        return _admin_page(entered=entered, record_error=NAME_TOO_LONG, status=400)

    stolen_at, time_error = _entered_time(wall, hat_tricks.clock())
    if stolen_at is None:
        return _admin_page(entered=entered, record_error=time_error, status=400)

    person = hat_tricks.store.find_or_create_person(thief)
    hat_tricks.store.record_steal(
        Steal(hat_id=hat.id, user_id=person.id, stolen_at=stolen_at),
        recorded_by=ADMIN_NAME,
    )
    flash(f"{person.name} stole the {hat.name}.")
    warning = _off_shift_warning(hat, stolen_at)
    if warning:
        flash(warning)
    return make_response(redirect(ADMIN_PAGE, code=303))


@bp.post("/admin/steals/<steal_id>/delete")
@require_admin
def delete_steal(steal_id: str) -> Response:
    hat_tricks = ext()
    if not STEAL_ID_PATTERN.fullmatch(steal_id):
        flash(STEAL_GONE)
        return make_response(redirect(ADMIN_PAGE, code=303))
    row = hat_tricks.store.delete_steal(steal_id)
    if row is None:
        flash(STEAL_GONE)
        return make_response(redirect(ADMIN_PAGE, code=303))
    if row.photo_id:
        try:
            hat_tricks.photos.delete(row.photo_id)
        except Exception:
            # The steal is already gone, which is what the admin asked for.
            # A photo left behind is unreachable from the app.
            current_app.logger.exception("could not delete photo %s", row.photo_id)
    flash(DELETED)
    return make_response(redirect(ADMIN_PAGE, code=303))


_ROW_START = re.compile(r"row-(\d+)-start")


def _editor_from_form() -> tuple[tuple[EditorRow, ...], str, int | None]:
    """The editor's state as the form posted it. A bad version comes back None."""
    indices = sorted(
        int(match.group(1))
        for key in request.form
        if (match := _ROW_START.fullmatch(key)) is not None
    )
    rows = tuple(
        EditorRow(
            start=request.form.get(f"row-{index}-start", "").strip(),
            hats=tuple(request.form.getlist(f"row-{index}-hats")),
            no_hats=f"row-{index}-no-hats" in request.form,
        )
        for index in indices
    )
    try:
        version = int(request.form.get("version", "").strip())
    except ValueError:
        version = None
    return rows, request.form.get("end", "").strip(), version


def _null_shift_error(rows: tuple[EditorRow, ...]) -> str | None:
    """Hats and the "No hats this shift" box have to agree, row by row."""
    for index, row in enumerate(rows, start=1):
        if not row.hats and not row.no_hats:
            return f"Shift {index} has no hats. Pick at least one, or tick 'No hats this shift'."
        if row.hats and row.no_hats:
            return f"Shift {index} has hats but is marked 'No hats this shift'."
    return None


def _editor_page(
    rows: tuple[EditorRow, ...],
    end: str,
    version: int,
    error: str | None = None,
    status: int = 200,
) -> Response:
    """The admin page with the editor as the form left it, not as it is stored."""
    read_only = ext().settings.schedule_override is not None
    editor = Editor(
        rows=rows,
        end=end,
        version=version,
        read_only=read_only,
        unreadable=_stored_schedule()[2],
        error=error,
    )
    return _admin_page(editor=editor, status=status)


@bp.post("/admin/schedule")
@require_admin
def save_schedule() -> Response:
    hat_tricks = ext()
    rows, end, version = _editor_from_form()
    op = request.form.get("op", "")

    if version is None:
        return _editor_page(rows, end, 0, SCHEDULE_UNREADABLE_FORM, 400)

    if op == "add":
        draft = add_shift(ScheduleDraft(rows=_draft_rows(rows), end=end))
        added = EditorRow(start=draft.rows[-1].start, hats=(), no_hats=False)
        return _editor_page((*rows, added), draft.end, version)

    if op.startswith("remove-"):
        try:
            index = int(op.removeprefix("remove-"))
        except ValueError:
            return _editor_page(rows, end, version, SCHEDULE_UNREADABLE_FORM, 400)
        kept = tuple(row for position, row in enumerate(rows) if position != index)
        return _editor_page(kept, end, version)

    if op != "save":
        return _editor_page(rows, end, version, SCHEDULE_UNREADABLE_FORM, 400)

    mismatch = _null_shift_error(rows)
    if mismatch is not None:
        return _editor_page(rows, end, version, mismatch, 400)

    if hat_tricks.settings.schedule_override is not None:
        return _editor_page(rows, end, version, SCHEDULE_REFUSED, 400)

    try:
        json_text = draft_to_json(ScheduleDraft(rows=_draft_rows(rows), end=end), hat_catalog())
    except ScheduleParseError as error:
        message = str(error)
        return _editor_page(rows, end, version, message[:1].upper() + message[1:], 400)
    except Exception as error:  # noqa: BLE001 - anything else is a malformed form
        current_app.logger.error("hat_schedule: %s", error)
        return _editor_page(rows, end, version, SCHEDULE_UNREADABLE_FORM, 400)

    if not hat_tricks.store.save_schedule(json_text, version, ADMIN_NAME):
        return _editor_page(rows, end, version, SCHEDULE_REFUSED, 400)

    flash(SCHEDULE_SAVED)
    return make_response(redirect(ADMIN_PAGE, code=303))


def _draft_rows(rows: tuple[EditorRow, ...]) -> tuple[DraftRow, ...]:
    return tuple(DraftRow(start=row.start, hats=row.hats) for row in rows)
