"""The admin tool: signing in, recording steals, the steal log, the schedule.

Access is a shared token (see auth.py). A GET without it goes to the sign-in
page; a POST without it writes nothing and says so.
"""

import re
import secrets
from collections.abc import Callable
from dataclasses import dataclass, replace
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
from hat_tricks.hats import HAT_IDS, HATS, Hat, hat_by_id, is_hat_id
from hat_tricks.schedule import (
    DraftRow,
    Schedule,
    ScheduleDraft,
    ScheduleParseError,
    ShiftPlanError,
    add_shift,
    draft_from_schedule,
    draft_to_json,
    generate_shifts,
    is_off_shift,
    parse_schedule,
)
from hat_tricks.score import Steal
from hat_tricks.store.types import (
    NAME_MAX,
    ConcurrentWrite,
    MidSelfieClaim,
    StealLogRow,
    name_key,
    normalize_name,
)
from hat_tricks.timeutil import from_pacific_wall
from hat_tricks.web.auth import ADMIN_NAME, EXPIRED, is_admin, sign_in, sign_out, token_matches
from hat_tricks.web.support import current_schedule, ext, on_shift_now, raw_schedule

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

CLAIM_GONE = "That mid-selfie claim is gone."
CLAIM_CONFIRMED = "Mid-selfie claim confirmed."
CLAIM_REJECTED = "Mid-selfie claim rejected."

# What the log calls each status. A claim the timestamp gate refused says so,
# because an admin who confirms it is overriding the clock, not the victim.
CLAIM_LABELS = {
    "rejected_gate": "rejected (outside the window)",
    "pending": "pending",
    "provisional": "provisional",
    "confirmed": "confirmed",
    "rejected": "rejected",
}

MERGE_PICK_NAMES = "Pick the name to merge away and the name to keep."
MERGE_SAME_PLAYER = "Those are the same player."
MERGE_UNCONFIRMED = "Tick the box to confirm the merge."
MERGE_RETRY = "The merge didn't happen. Reload the page and try again."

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

GENERATE_BAD_TIME = "The first shift's start and the last shift's end each need a date and time."
GENERATE_NOT_A_NUMBER = (
    "The shift length, the hats per shift and the null shifts each need a whole number."
)
GENERATE_DST_WINDOW = (
    "That window crosses the end of daylight saving, when the clock repeats an hour. "
    "The editor's rows cannot tell the two hours apart, so generate the shifts before "
    "the change and after it separately."
)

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
class MergeEntered:
    """What the admin typed into the merge form, so an error page can give it back."""

    from_name: str = ""
    into_name: str = ""


def merge_unknown_name(name: str) -> str:
    return f'There\'s no player named "{name}".'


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
class Generator:
    """The "Generate shifts" form, as the admin left it.

    The values are kept as strings so a refusal can give back what was typed.
    """

    start: str = ""
    end: str = ""
    minutes: str = "60"
    hats_per_shift: str = "2"
    null_shifts: str = "0"
    error: str | None = None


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
    claim_id: str | None = None
    claim_label: str | None = None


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
    """The six hats in their usual order, the ones on shift now marked."""
    on_shift = on_shift_now(at)
    return [HatChoice(hat=hat_by_id(hat_id), on_shift=hat_id in on_shift) for hat_id in HAT_IDS]


def _log_entries(rows: list[StealLogRow], claims: list[MidSelfieClaim]) -> list[LogEntry]:
    """The steal log, with the off-shift flag worked out against the schedule now.

    The flag is not stored, so editing the schedule changes which steals carry
    it. A schedule that cannot be read counts as empty.
    """
    schedule = current_schedule()
    by_steal = {claim.steal_id: claim for claim in claims}
    entries: list[LogEntry] = []
    for row in rows:
        claim = by_steal.get(row.id)
        entries.append(
            LogEntry(
                id=row.id,
                hat=hat_by_id(row.hat_id),
                thief=row.thief,
                at_label=format_shift_time(row.stolen_at),
                recorded_by=row.recorded_by,
                photo_url=f"/photos/{row.photo_id}.jpg" if row.photo_id else None,
                off_shift=is_off_shift(schedule, row.hat_id, row.stolen_at),
                claim_id=claim.id if claim is not None else None,
                claim_label=CLAIM_LABELS.get(claim.status) if claim is not None else None,
            )
        )
    return entries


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
        return parse_schedule(raw), version, False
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
    return [
        ReadOnlyShift(
            label=f"{format_shift_time(shift.start)} to {format_shift_time(shift.end)}",
            hats=", ".join(hat_by_id(hat_id).name for hat_id in shift.hats) or "No hats",
        )
        for shift in schedule
    ]


def _stored_generator(editor: Editor) -> Generator:
    """The generator form's defaults: the window the editor is showing."""
    return Generator(start=editor.rows[0].start if editor.rows else "", end=editor.end)


def _admin_page(
    *,
    entered: Entered | None = None,
    record_error: str | None = None,
    merge_entered: MergeEntered | None = None,
    merge_error: str | None = None,
    editor: Editor | None = None,
    generator: Generator | None = None,
    status: int = 200,
) -> Response:
    hat_tricks = ext()
    log = hat_tricks.store.list_steal_log()
    if editor is None:
        editor = _stored_editor()
    if generator is None:
        generator = _stored_generator(editor)
    html = render_template(
        "admin/index.html",
        choices=_hat_choices(hat_tricks.clock()),
        entered=entered or Entered(),
        record_error=record_error,
        merge_entered=merge_entered or MergeEntered(),
        merge_error=merge_error,
        people=hat_tricks.store.list_people(),
        name_max=NAME_MAX,
        log=_log_entries(log, hat_tricks.store.list_mid_selfie_claims()),
        steal_count=len(log),
        editor=editor,
        generator=generator,
        hats=HATS,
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
        schedule = parse_schedule(raw_schedule())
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

    if not is_hat_id(hat_value):
        return _admin_page(entered=entered, record_error=PICK_A_HAT, status=400)
    hat = hat_by_id(hat_value)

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


@bp.post("/admin/claims/<claim_id>/decide")
@require_admin
def decide_claim(claim_id: str) -> Response:
    """Confirm or reject a mid-selfie claim, whatever its status was."""
    hat_tricks = ext()
    decision = request.form.get("decision", "")
    if not STEAL_ID_PATTERN.fullmatch(claim_id) or decision not in ("confirm", "reject"):
        flash(CLAIM_GONE)
        return make_response(redirect(ADMIN_PAGE, code=303))
    claim = hat_tricks.store.decide_mid_selfie_claim(
        claim_id,
        status="confirmed" if decision == "confirm" else "rejected",
        decided_by="admin",
        decided_at=hat_tricks.clock(),
    )
    if claim is None:
        flash(CLAIM_GONE)
    else:
        flash(CLAIM_CONFIRMED if decision == "confirm" else CLAIM_REJECTED)
    return make_response(redirect(ADMIN_PAGE, code=303))


@bp.post("/admin/players/merge")
@require_admin
def merge_players() -> Response:
    hat_tricks = ext()
    from_value = request.form.get("from_name", "")
    into_value = request.form.get("into_name", "")
    entered = MergeEntered(from_name=from_value, into_name=into_value)

    def refuse(message: str) -> Response:
        return _admin_page(merge_entered=entered, merge_error=message, status=400)

    from_name = normalize_name(from_value)
    into_name = normalize_name(into_value)
    if not from_name or not into_name:
        return refuse(MERGE_PICK_NAMES)
    if not request.form.get("confirm"):
        return refuse(MERGE_UNCONFIRMED)

    people = {name_key(person.name): person for person in hat_tricks.store.list_people()}
    merged_away = people.get(name_key(from_name))
    kept = people.get(name_key(into_name))
    if merged_away is None:
        return refuse(merge_unknown_name(from_name))
    if kept is None:
        return refuse(merge_unknown_name(into_name))
    if merged_away.id == kept.id:
        return refuse(MERGE_SAME_PLAYER)

    # The names came from list_people, so the only way the store refuses now is
    # a change between that read and this write, which the admin can retry. A
    # merge that lost every attempt to another writer is the same situation.
    try:
        hat_tricks.store.merge_people(merged_away.id, kept.id)
    except (ValueError, ConcurrentWrite) as error:
        current_app.logger.error("merge_people: %s", error)
        return refuse(MERGE_RETRY)

    flash(f"Merged {merged_away.name} into {kept.name}.")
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
        json_text = draft_to_json(ScheduleDraft(rows=_draft_rows(rows), end=end))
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


def _sentence(message: str) -> str:
    """A generator refusal as the page shows it."""
    return message[:1].upper() + message[1:] + "."


def _survives_the_editor(draft: ScheduleDraft, schedule: Schedule) -> bool:
    """Whether the editor's rows still mean the schedule that was generated.

    The rows hold Pacific wall-clock times, which cannot name an instant in
    the hour that repeats when daylight saving ends. A generated pattern
    across that hour would either be rejected on save or saved as a different
    set of shifts, so the round trip is checked before the rows are shown.
    """
    try:
        return parse_schedule(draft_to_json(draft)) == schedule
    except ScheduleParseError:
        return False


@bp.post("/admin/schedule/generate")
@require_admin
def generate_schedule() -> Response:
    """Fill the editor with a generated pattern. Nothing is saved here.

    The seed is new on every request, so pressing the button again gives
    another pattern for the same numbers.
    """
    typed = Generator(
        start=request.form.get("gen-start", "").strip(),
        end=request.form.get("gen-end", "").strip(),
        minutes=request.form.get("gen-minutes", "").strip(),
        hats_per_shift=request.form.get("gen-hats-per-shift", "").strip(),
        null_shifts=request.form.get("gen-null-shifts", "").strip(),
    )

    def refused(message: str) -> Response:
        return _admin_page(generator=replace(typed, error=message), status=400)

    try:
        version = int(request.form.get("version", "").strip())
    except ValueError:
        return refused(SCHEDULE_UNREADABLE_FORM)
    if ext().settings.schedule_override is not None:
        return refused(SCHEDULE_FROM_ENV)

    start = from_pacific_wall(typed.start)
    end = from_pacific_wall(typed.end)
    if start is None or end is None:
        return refused(GENERATE_BAD_TIME)
    try:
        minutes = int(typed.minutes)
        hats_per_shift = int(typed.hats_per_shift)
        null_shifts = int(typed.null_shifts)
    except ValueError:
        return refused(GENERATE_NOT_A_NUMBER)

    try:
        schedule = generate_shifts(
            start=start,
            end=end,
            shift_minutes=minutes,
            hats_per_shift=hats_per_shift,
            null_shifts=null_shifts,
            seed=secrets.randbelow(2**32),
        )
    except ShiftPlanError as error:
        return refused(_sentence(str(error)))

    draft = draft_from_schedule(schedule)
    if not _survives_the_editor(draft, schedule):
        return refused(GENERATE_DST_WINDOW)
    editor = Editor(
        rows=tuple(
            EditorRow(start=row.start, hats=tuple(row.hats), no_hats=not row.hats)
            for row in draft.rows
        ),
        end=draft.end,
        version=version,
        unreadable=_stored_schedule()[2],
    )
    return _admin_page(editor=editor, generator=typed)
