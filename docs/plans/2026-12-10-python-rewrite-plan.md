# Implementation plan: Hat Tricks Python rewrite

This plan implements `docs/specs/2026-12-10-python-rewrite.md`. Read the spec first; where this plan and the spec disagree, the spec wins and the disagreement should be reported to the orchestrator.

The behavior reference is the TypeScript app on branch `port`, readable (read only) in the worktree `/home/jkop/Code/hat-tricks/.claude/worktrees/port`. Its test files are the behavior contract. Paths below that start with `port:` are relative to that worktree.

## 1. How the work is organized

Five tracks, each done by one agent in its own git worktree on its own branch. The orchestrator merges each finished branch onto `python` by rebasing it, rerunning the checks, and fast-forwarding.

| Track | Branch | Depends on | Can start | Size |
| --- | --- | --- | --- | --- |
| A: scaffold and shared types | `py-a-scaffold` | nothing | now | about 1 to 1.5 hours |
| B: game logic | `py-b-logic` | A merged | after A | about 2 to 3 hours |
| C: storage and photos | `py-c-store` | A merged | after A | about 2 to 3 hours |
| D: Flask web app | `py-d-web` | A merged; B and C merged before its last milestone | after A | about 4 to 6 hours |
| E: visual check and deploy docs | `py-e-visual` | D merged (deploy docs only need A) | after D (docs after A) | about 2 to 3 hours |

B, C and D run in parallel. The orchestrator merges Track B one milestone at a time (schedule, then fmt, then score and view, then drafts), and Track D rebases onto `python` after each of those merges. Until the schedule, fmt and view milestones have merged, D works only on the parts that need none of them: settings, image processing, the photo route and admin sign-in, all against the fakes from A. D runs its integration test after C has merged.

Track D is the largest. The orchestrator may run it as two agents, D1 (app factory, config, public page, report flow, photo route, base template, `site.css`) and D2 (admin blueprint, admin templates, `admin.css`). D2 starts only after D1 has committed the app factory, the placeholder blueprints and the base classes in `site.css`. Section 8 gives the file split. If it is one agent, ignore the split.

### Rules for every track

- Python 3.12. Run everything through `uv`: `uv sync`, `uv run pytest`, `uv run ruff check`, `uv run ruff format --check`. All three must pass before every commit.
- Write the tests named in your track first, see them fail, then write the code. Commit tests and code together at each milestone listed for the track.
- Commit messages are conventional (`feat:`, `test:`, `chore:`, `fix:`, `docs:`, `style:`) and end with a blank line and then the line `Co-Authored-By: Claude Fable 5.1 <noreply@anthropic.com>`.
- Each track keeps its test fixtures in the `conftest.py` of its own test directory (`tests/core/` for A, `tests/logic/` for B, `tests/store/` for C, `tests/web/` for D). Track A owns `tests/conftest.py`, which holds nothing specific to one track. Shared test helpers that more than one track imports are only `tests/fakes.py` (A) and `tests/logic/decoy_fixture.py` (B).
- Touch only the files your track owns (listed per track). If you need a change in a file another track owns, or a new dependency, stop that part and tell the orchestrator. Only Track A edits `pyproject.toml` and `uv.lock`.
- Do not change the shared signatures in section 4. If one is wrong, tell the orchestrator, who will change it on `python` and tell the other tracks.
- Every `datetime` passed between modules is timezone-aware. Functions that take a datetime raise `ValueError` on a naive one.
- TypeScript test cases are translated one for one. Each `describe` block becomes a test class `Test<DescribeNameInCamelCase>` (or a module when the TS file has one block), and each `it` becomes a function named `test_` plus the `it` string in lower case with every run of non-alphanumeric characters replaced by one underscore. Example: `it("gives 1, 3, 5 for three changes held through")` becomes `test_gives_1_3_5_for_three_changes_held_through`. Where this plan changes a case because of the rule relaxations, it says so and gives the new name.
- Do not edit the rules text in `port:src/components/Rules.tsx`. Copy it character for character, including the curly apostrophes.

## 2. Versions, dependencies, settings

Python version: 3.12 (`requires-python = ">=3.12"`, `.python-version` containing `3.12`, Docker base `python:3.12-slim`).

Runtime dependencies (minimum versions):

| Package | Minimum |
| --- | --- |
| flask | 3.1 |
| sqlalchemy | 2.0.36 |
| pillow | 11.0 |
| pillow-heif | 0.20 |
| psycopg[binary] | 3.2.3 |
| google-cloud-storage | 2.19 |
| gunicorn | 23.0 |

Development group `dev`: pytest 8.3, ruff 0.8. Group `visual` (Track E only, not installed in Docker): playwright 1.49.

`pillow-heif` is not in the spec. It lets Pillow open HEIC photos, which some Android phones and some iPhone library picks upload. See section 10.

Environment variables. The first six are named in the spec. The two photo variables are chosen by this plan.

| Variable | Meaning | Default |
| --- | --- | --- |
| `APP_ENV` | `production` turns off preview overrides and requires `SECRET_KEY` | unset (development) |
| `SECRET_KEY` | Flask session signing key | development: random per process with a logged warning; production: startup fails if unset |
| `HAT_TRICKS_ADMIN_TOKEN` | shared admin token; unset closes the admin tool | unset |
| `DATABASE_URL` | Postgres URL; when set, used instead of SQLite | unset |
| `HAT_TRICKS_DB` | SQLite file path | `./data/hat-tricks.db` |
| `HAT_TRICKS_SCHEDULE` | schedule JSON; when set, the game uses it and the editor is read only | unset |
| `HAT_TRICKS_PHOTOS_DIR` | photo directory for the disk backend | `./data/photos` |
| `HAT_TRICKS_PHOTOS_BUCKET` | GCS bucket name; when set, photos go to GCS instead of disk | unset |

`DATABASE_URL` values starting with `postgres://` or `postgresql://` are rewritten to `postgresql+psycopg://` before being passed to SQLAlchemy. Query parameters such as `sslmode=require` pass through.

The user has not yet chosen between Neon Postgres and a JSON store kept in the GCS bucket for the hosted deployment. The Postgres backend is built either way. A GCS JSON `HatStore` would be one extra Track C module behind the same protocol, with its own factory branch and the same contract tests, and is added only if the user picks it.

## 3. The schedule JSON format

The stored schedule, the `HAT_TRICKS_SCHEDULE` value, and the preview `schedule` query parameter all use the format that `parseSchedule` in `port:src/lib/schedule.ts` reads. Python must accept everything the TypeScript parser accepts, with the two relaxations below, and reject the rest with the same messages.

Accepted input:

- `None`, the empty string, or a string of only whitespace means an empty schedule. `[]` is also an empty schedule.
- Otherwise the text must be JSON whose top level is an array. Each element is an object with the keys `start`, `end` and `hats`. Other keys are ignored.
- `start` and `end` are strings matching this regular expression (seconds optional, fraction of 1 to 3 digits optional, offset required as `Z` or `+HH:MM` / `-HH:MM`):

  ```
  ^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})(?::(\d{2})(?:\.(\d{1,3}))?)?(Z|([+-])(\d{2}):(\d{2}))$
  ```

  The date and time must be a valid calendar date and time (no February 30, no hour 25, no minute 60, no second 60). The TS parser detects these by building the date and checking that `Date.UTC` did not roll any field over; Python gets the same result from the `ValueError` that the `datetime` constructor raises. The Python tests use the same five strings as the TS test `rejects calendar-invalid timestamps and out-of-range offsets`. Offset hours must be at most 14 and offset minutes at most 59. A fraction of fewer than three digits is padded on the right (`.5` is 500 ms).
- `end` must be later than `start`.
- `hats` is an array of hat ids from `wizard`, `saucer`, `fuzzy`, `slouch`, `tricorn`, `crown`, with no duplicates. **Relaxation:** the array may hold 0 to 6 ids. The TypeScript checks "must not be empty" and "at most two ids" are removed.
- Shifts are contiguous: each shift's `start` must be the same instant as the previous shift's `end` (offsets may differ). This also rules out overlap and out-of-order shifts.

Checks run in this order for each entry: object check, `start`, `end`, end after start, `hats`, contiguity. The first failure raises `ScheduleParseError` with one of these messages, where `N` is the 1-based position:

- `not valid JSON: <parser message>`
- `must be a JSON array of shifts`
- `shift N: must be an object`
- `shift N: start must be a string` (and the same for `end`)
- `shift N: start must be an ISO timestamp with an offset: <value>`
- `shift N: start is not a valid date and time: <value>`
- `shift N: start has an out-of-range offset: <value>`
- `shift N: end must be after start`
- `shift N: hats must be an array`
- `shift N: unknown hat id: <json.dumps(entry, separators=(",", ":"), ensure_ascii=False)>` (this matches `JSON.stringify(entry)`, for example `"beanie"` with the quotes)
- `shift N: duplicate hat id: <id>`
- `shift N: must start when the previous shift ends (shifts are contiguous)`

Output written by Python (`draft_to_json`) is compact JSON with keys in the order `start`, `end`, `hats`, and instants written by `to_iso` in UTC with milliseconds, for example:

```json
[{"start":"2020-01-03T22:00:00.000Z","end":"2020-01-04T02:00:00.000Z","hats":["wizard"]},{"start":"2020-01-04T02:00:00.000Z","end":"2020-01-04T06:00:00.000Z","hats":[]}]
```

The TypeScript parser reads this output as long as every shift has one or two hats.

## 4. Shared signatures (Track A writes these files; other tracks code against them)

Track A creates every file in this section. For `hats.py`, `timeutil.py`, `store/types.py` (helper functions) and `photos/types.py` (helpers), A writes the full implementation. For `schedule.py`, `score.py`, `fmt.py` and `view.py`, A writes the types and constants in full and every function as a stub whose body is `raise NotImplementedError`; Track B replaces the stub bodies. For `store/__init__.py` and `photos/__init__.py`, A writes the factory stubs; Track C replaces them.

### 4.1 `hat_tricks/hats.py` (A, full)

```python
from dataclasses import dataclass
from typing import Literal, TypeGuard

HatId = Literal["wizard", "saucer", "fuzzy", "slouch", "tricorn", "crown"]

HAT_IDS: tuple[HatId, ...] = ("wizard", "saucer", "fuzzy", "slouch", "tricorn", "crown")


@dataclass(frozen=True)
class Hat:
    id: HatId
    name: str
    art: str  # f"/images/hat-tricks/{id}.svg"
    photo: str | None  # f"/images/hat-tricks/{id}.jpg"


# Names, in HAT_IDS order: "Wizard hat", "Alien saucer", "Sparkly fuzzy hat",
# "Satin slouch hat", "Pirate tricorn", "Spiked crown".
HATS: tuple[Hat, ...]


def is_hat_id(value: object) -> TypeGuard[HatId]: ...
def hat_by_id(hat_id: HatId) -> Hat: ...  # KeyError for an unknown id
```

### 4.2 `hat_tricks/timeutil.py` (A, full)

```python
from datetime import UTC, datetime
from zoneinfo import ZoneInfo

PACIFIC = ZoneInfo("America/Los_Angeles")


def utc_now() -> datetime: ...
    # datetime.now(UTC)

def to_iso(at: datetime) -> str: ...
    # UTC with milliseconds, like JS toISOString: "2020-01-01T18:00:00.000Z".
    # Microseconds are truncated to milliseconds.

def parse_iso_instant(value: object) -> datetime | None: ...
    # For preview parameters and fmt string inputs. Non-strings and unparseable
    # strings give None. Uses datetime.fromisoformat (accepts "Z"). A result
    # without an offset is taken as UTC. The result is converted to UTC.

def to_pacific_wall(at: datetime) -> str: ...
    # "2026-11-06T14:00", the datetime-local value in Pacific time.

def from_pacific_wall(wall: str) -> datetime | None: ...
    # Parses "YYYY-MM-DDTHH:MM" (surrounding whitespace allowed) as Pacific
    # wall time and returns the UTC instant, or None if malformed or not a
    # calendar date. Ambiguous and skipped wall times use fold=0.
```

### 4.3 `hat_tricks/schedule.py` (A types and stubs, B bodies)

```python
from dataclasses import dataclass
from datetime import datetime
from typing import Literal

from hat_tricks.hats import HatId


class ScheduleParseError(ValueError):
    pass


@dataclass(frozen=True)
class Shift:
    start: datetime
    end: datetime
    hats: tuple[HatId, ...]  # 0 to 6 ids


Schedule = tuple[Shift, ...]


@dataclass(frozen=True)
class OnState:
    hats: tuple[HatId, ...]  # never empty
    ends_at: datetime
    next_ends_at: datetime | None
    kind: Literal["on"] = "on"


@dataclass(frozen=True)
class OffState:
    next_starts_at: datetime
    kind: Literal["off"] = "off"


@dataclass(frozen=True)
class DoneState:
    kind: Literal["done"] = "done"


@dataclass(frozen=True)
class StandingState:
    hats: tuple[HatId, ...]
    kind: Literal["standing"] = "standing"


ShiftState = OnState | OffState | DoneState | StandingState

STANDING_HATS: tuple[HatId, ...] = ("tricorn",)

Bound = Literal["open", "closed"]


@dataclass(frozen=True)
class DraftRow:
    start: str  # Pacific wall time "YYYY-MM-DDTHH:MM", or "" if not filled in
    hats: tuple[str, ...]  # as submitted; draft_to_json rejects unknown ids


@dataclass(frozen=True)
class ScheduleDraft:
    rows: tuple[DraftRow, ...]
    end: str  # Pacific wall time of the last shift's end, or ""


def parse_schedule(raw: str | None) -> Schedule: ...
def current_shift(schedule: Schedule, now: datetime) -> Shift | None: ...
def next_shift(schedule: Schedule, now: datetime) -> Shift | None: ...
def shift_state(schedule: Schedule, now: datetime) -> ShiftState: ...
def stealable_hats(schedule: Schedule, at: datetime) -> tuple[HatId, ...]: ...
def is_off_shift(schedule: Schedule, hat_id: HatId, at: datetime) -> bool: ...
def draft_from_schedule(schedule: Schedule) -> ScheduleDraft: ...
def draft_to_json(draft: ScheduleDraft) -> str: ...
def add_shift(draft: ScheduleDraft) -> ScheduleDraft: ...
def shift_changes_between(
    schedule: Schedule,
    from_: datetime,
    to: datetime,
    *,
    from_bound: Bound = "open",
    to_bound: Bound = "closed",
) -> list[datetime]: ...
```

### 4.4 `hat_tricks/score.py` (A types and stubs, B bodies)

```python
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta

from hat_tricks.hats import HatId
from hat_tricks.schedule import Schedule


@dataclass(frozen=True)
class Steal:
    hat_id: HatId
    user_id: str  # person id
    stolen_at: datetime


@dataclass(frozen=True)
class Tally:
    user_id: str
    steals: int
    points: int


@dataclass(frozen=True)
class HatScores:
    overall: list[Tally]  # in first-seen order
    by_hat: dict[HatId, list[Tally]]  # one key per hat in HAT_IDS


@dataclass(frozen=True)
class LeaderRow:
    rank: int
    user_id: str
    name: str
    steals: int
    points: int


THEFT_POINTS = 5
DEFAULT_GRACE = timedelta(seconds=60)


def score_hats(
    schedule: Schedule,
    steals: Sequence[Steal],
    now: datetime,
    *,
    grace: timedelta = DEFAULT_GRACE,
) -> HatScores: ...
def rank_tallies(tallies: Sequence[Tally], names: Mapping[str, str]) -> list[LeaderRow]: ...
def last_steals(steals: Sequence[Steal], now: datetime) -> dict[HatId, Steal]: ...
```

### 4.5 `hat_tricks/fmt.py` (A stubs, B bodies)

```python
from datetime import datetime


def format_shift_time(at: datetime | str) -> str: ...  # "Sat 3:45 PM", Pacific
def format_clock_time(at: datetime | str) -> str: ...  # "Sat 3:45:07 PM", Pacific
# A str is parsed with parse_iso_instant; an unparseable str raises ValueError.
```

### 4.6 `hat_tricks/view.py` (A types and stubs, B bodies)

```python
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Literal

from hat_tricks.hats import HatId
from hat_tricks.score import LeaderRow, Steal
from hat_tricks.store.types import StealLogRow


@dataclass(frozen=True)
class LastStolen:
    name: str
    at_label: str


@dataclass(frozen=True)
class HatCardView:
    id: HatId
    name: str
    art: str
    photo: str  # hat.photo, or hat.art when the hat has no photo
    last_stolen: LastStolen | None


@dataclass(frozen=True)
class OnView:
    hats: tuple[HatCardView, ...]
    ends_at: str  # to_iso
    ends_at_label: str
    next_line: str | None  # "The shift after that ends at Wed 12:00 PM"
    kind: Literal["on"] = "on"


@dataclass(frozen=True)
class OffView:
    next_starts_at: str
    next_starts_at_label: str
    kind: Literal["off"] = "off"


@dataclass(frozen=True)
class DoneView:
    kind: Literal["done"] = "done"


@dataclass(frozen=True)
class StandingView:
    hats: tuple[HatCardView, ...]
    kind: Literal["standing"] = "standing"


StateView = OnView | OffView | DoneView | StandingView


@dataclass(frozen=True)
class PerHatBoard:
    id: HatId
    name: str
    rows: tuple[LeaderRow, ...]


@dataclass(frozen=True)
class HatTricksView:
    now_iso: str
    now_label: str
    state: StateView
    overall: tuple[LeaderRow, ...]
    per_hat: tuple[PerHatBoard, ...]


@dataclass(frozen=True)
class RecentStealView:
    id: str
    thief: str  # public_name of the thief
    hat_id: HatId
    hat_name: str
    at_label: str  # format_shift_time(stolen_at)
    image: str  # "/photos/<photo_id>.jpg", or the hat's art when there is no photo
    has_photo: bool


@dataclass(frozen=True)
class PreviewData:
    steals: tuple[Steal, ...]
    names: dict[str, str]


@dataclass(frozen=True)
class PreviewOverrides:
    raw_schedule: str
    now: datetime | None = None
    data: PreviewData | None = None


RECENT_STEALS_LIMIT = 12


def build_hat_tricks_view(
    *,
    raw_schedule: str | None,
    steals: Sequence[Steal],
    names: Mapping[str, str],
    now: datetime,
    on_schedule_error: Callable[[Exception], None] | None = None,
) -> HatTricksView: ...
def build_recent_steals(
    rows: Sequence[StealLogRow], now: datetime, limit: int = RECENT_STEALS_LIMIT
) -> tuple[RecentStealView, ...]: ...
    # rows newest first (as list_steal_log returns them); skips rows with
    # stolen_at > now; returns at most `limit`.
def preview_overrides(
    params: Mapping[str, str | Sequence[str]], app_env: str | None
) -> PreviewOverrides | None: ...
    # A str value is used as is; a sequence gives its first element.
def view_to_json(value: object) -> str: ...
    # json.dumps(dataclasses.asdict(value), default=str); used by secrecy tests.
```

### 4.7 `hat_tricks/store/types.py` (A, full)

```python
import re
from dataclasses import dataclass
from datetime import datetime
from typing import NamedTuple, Protocol

from hat_tricks.hats import HatId
from hat_tricks.score import Steal

NAME_MAX = 60  # longest accepted thief or reporter name, after normalize_name


@dataclass(frozen=True)
class Person:
    id: str  # str(uuid4())
    name: str  # display name: the first spelling seen, after normalize_name


@dataclass(frozen=True)
class StealLogRow:
    id: str  # str(uuid4())
    hat_id: HatId
    person_id: str
    thief: str  # the person's stored name (not public_name)
    stolen_at: datetime
    recorded_by: str | None  # "admin", or the reporter's name
    photo_id: str | None


@dataclass(frozen=True)
class StoredSchedule:
    raw: str | None
    version: int  # 0 when nothing has been saved, and always 0 for an override


class LoadedSteals(NamedTuple):
    steals: list[Steal]  # oldest first: stolen_at, then created_at, then id
    names: dict[str, str]  # person id -> public_name


def public_name(name: str | None) -> str: ...
    # Stripped name, or "Someone" when None or blank.
def normalize_name(name: str) -> str: ...
    # Strip, and collapse every run of whitespace to one space.
def name_key(name: str) -> str: ...
    # normalize_name(name).casefold(); the find-or-create key.


class HatStore(Protocol):
    def load_steals(self) -> LoadedSteals: ...
    def list_steal_log(self) -> list[StealLogRow]: ...
        # newest first: stolen_at desc, then created_at desc, then id desc
    def list_people(self) -> list[Person]: ...
        # every person, sorted by name.casefold(); for the admin datalist
    def find_or_create_person(self, name: str) -> Person: ...
        # matches on name_key; creates with normalize_name(name) when absent.
        # ValueError if normalize_name(name) is empty or longer than NAME_MAX.
        # Two concurrent calls with the same key return the same person.
    def record_steal(
        self, steal: Steal, recorded_by: str, photo_id: str | None = None
    ) -> str: ...
        # returns the new steal id
    def delete_steal(self, steal_id: str) -> StealLogRow | None: ...
        # returns the deleted row, or None if there was none
    def load_schedule(self) -> StoredSchedule: ...
    def save_schedule(self, json_text: str, expected_version: int, updated_by: str) -> bool: ...
        # False, and nothing written, if the stored version is not
        # expected_version or a schedule override is set. Success sets
        # version to expected_version + 1.
```

### 4.8 `hat_tricks/photos/types.py` (A, full)

```python
import re
from typing import Protocol

PHOTO_ID_PATTERN = re.compile(r"[0-9a-f]{32}")


def new_photo_id() -> str: ...  # uuid4().hex
def is_photo_id(value: str) -> bool: ...  # PHOTO_ID_PATTERN.fullmatch


class PhotoStore(Protocol):
    def put(self, jpeg: bytes) -> str: ...  # stores the bytes, returns a new id
    def get(self, photo_id: str) -> bytes | None: ...  # None if absent
    def delete(self, photo_id: str) -> None: ...  # no error if absent
# Every backend raises ValueError for an id that fails is_photo_id.
```

### 4.9 Factories (A stubs, C bodies)

```python
# hat_tricks/store/__init__.py
from hat_tricks.store.types import HatStore

def open_store(
    *, database_url: str | None, sqlite_path: str, schedule_override: str | None
) -> HatStore: ...
    # Postgres when database_url is set, else SQLite at sqlite_path (parent
    # directory created). Creates the schema if missing.

# hat_tricks/photos/__init__.py
from hat_tricks.photos.types import PhotoStore

def open_photo_store(*, photos_dir: str, bucket: str | None) -> PhotoStore: ...
    # GCS when bucket is set, else a directory on disk.
```

Both factories import their backend modules inside the function body, so importing `hat_tricks.store.types` (which `view.py` does) does not import SQLAlchemy engines or the GCS client.

### 4.10 Web entry points (D)

These are not written by A, but other tracks (E, and A's Dockerfile) refer to them.

```python
# hat_tricks/web/config.py
@dataclass(frozen=True)
class Settings:
    app_env: str | None
    secret_key: str
    admin_token: str | None
    database_url: str | None
    sqlite_path: str
    schedule_override: str | None
    photos_dir: str
    photos_bucket: str | None
    max_photo_bytes: int = 10 * 1024 * 1024

    @classmethod
    def from_env(cls, environ: Mapping[str, str]) -> "Settings": ...

# hat_tricks/web/__init__.py
def create_app(
    settings: Settings | None = None,
    *,
    store: HatStore | None = None,
    photos: PhotoStore | None = None,
    clock: Callable[[], datetime] = utc_now,
) -> Flask: ...
```

Gunicorn runs `hat_tricks.web:create_app()`.

### 4.11 Test fakes (A, full): `tests/fakes.py`

- `MemoryHatStore(people: Iterable[Person] = (), schedule_override: str | None = None, clock: Callable[[], datetime] = utc_now)`: implements `HatStore` with lists and a `threading.Lock`. It also has a `fail_load_schedule: bool` attribute; when true, `load_schedule` raises `RuntimeError("network")` (for the admin test that the off-shift check failing does not fail the record), and `fail_find_or_create: bool` and `fail_record_steal: bool` attributes; when true, those methods raise `RuntimeError("store down")` (for the report clean-up test).
- `MemoryPhotoStore()`: implements `PhotoStore` with a dict; exposes `.photos: dict[str, bytes]`.

Track C's contract tests run against `MemoryHatStore` as well as the SQL store, so the fake and the database agree.

## 5. Track A: scaffold and shared types

Owner of: deleting the Next.js tree; `pyproject.toml`, `uv.lock`, `.python-version`, `.gitignore`, `.dockerignore`, `Dockerfile`, `README.md`; `hat_tricks/__init__.py`, `hat_tricks/hats.py`, `hat_tricks/timeutil.py`, the stub files listed in section 4 (`schedule.py`, `score.py`, `fmt.py`, `view.py`, `store/__init__.py`, `store/types.py`, `photos/__init__.py`, `photos/types.py`), empty `hat_tricks/web/__init__.py` containing only a `create_app` stub; `hat_tricks/static/images/hat-tricks/*` and `hat_tricks/static/fonts/*` (moved with `git mv`); `tests/__init__.py`, `tests/conftest.py` (nothing track-specific), `tests/fakes.py`, `tests/core/__init__.py`, `tests/core/conftest.py`, `tests/core/test_hats.py`, `tests/core/test_timeutil.py`, `tests/core/test_store_types.py`, `tests/core/test_fakes.py`.

Steps and commit boundaries:

1. `chore: remove the Next.js tree`. Delete `src/lib`, `src/test`, `eslint.config.mjs`, `next.config.ts`, `.nvmrc`, `package.json`, `pnpm-lock.yaml`, `postcss.config.mjs`, `prettier.config.mjs`, `.prettierignore`, `tsconfig.json`, `vitest.config.mts`. Move `public/images/hat-tricks/*` to `hat_tricks/static/images/hat-tricks/` and `src/app/fonts/*` to `hat_tricks/static/fonts/` with `git mv`. Replace `.gitignore` with Python entries (`.venv/`, `__pycache__/`, `*.pyc`, `.pytest_cache/`, `.ruff_cache/`, `/data/`, `.env*`, `!.env.example`, `/.claude/worktrees/`, `/.worktrees/`, `/visual/`).
2. `chore: add the uv project, ruff config and package skeleton`. `pyproject.toml` with the dependencies in section 2, build backend hatchling with `packages = ["hat_tricks"]`, `[tool.pytest.ini_options]` with `testpaths = ["tests"]`, `pythonpath = ["."]`, `addopts = "-ra --strict-markers"`, and ruff:

   ```toml
   [tool.ruff]
   line-length = 100
   target-version = "py312"

   [tool.ruff.lint]
   select = ["E", "F", "W", "I", "B", "UP", "SIM"]
   ```

   Run `uv lock` and commit `uv.lock`. Add `.python-version` and `.env.example` listing the variables in section 2 with comments (the schedule example must be made up, like the TS one).
3. `feat: add hats and Pacific time helpers`. Tests first:
   - `tests/core/test_hats.py`, translated from `port:src/lib/hats.test.ts`: `test_lists_the_six_hats_in_order_with_their_names`, `test_points_each_hat_at_its_line_art_and_photo`, `test_recognises_hat_ids` (also `is_hat_id(None)` and `is_hat_id(42)` are false), `test_looks_a_hat_up_by_id`.
   - `tests/core/test_timeutil.py` (new; TS had no time tests): `test_to_iso_writes_utc_with_milliseconds`, `test_to_iso_truncates_microseconds`, `test_to_iso_refuses_a_naive_datetime`, `test_to_pacific_wall_in_winter` (`2020-01-03T22:00Z` gives `2020-01-03T14:00`), `test_to_pacific_wall_in_summer` (`2020-07-03T21:00Z` gives `2020-07-03T14:00`), `test_from_pacific_wall_round_trips`, `test_from_pacific_wall_allows_surrounding_whitespace`, `test_from_pacific_wall_rejects_malformed_and_impossible_values` (`"soon"`, `""`, `"2020-02-30T10:00"`, `"2020-01-01T10:00:00"`), `test_from_pacific_wall_uses_the_first_of_two_ambiguous_times` (`2020-11-01T01:30` gives `2020-11-01T08:30Z`), `test_from_pacific_wall_in_the_spring_gap` (`2020-03-08T02:30` gives `2020-03-08T10:30Z`), `test_parse_iso_instant_accepts_z_and_offsets`, `test_parse_iso_instant_treats_a_missing_offset_as_utc`, `test_parse_iso_instant_returns_none_for_junk` (`"not a time"`, `"whenever"`, `None`, `42`).
4. `feat: add the shared types, protocols and test fakes`. All stub files from section 4. Tests first:
   - `tests/core/test_store_types.py`: `test_public_name_falls_back_to_someone`, `test_normalize_name_collapses_whitespace`, `test_name_key_ignores_case_and_spacing` (`"  ada   LOVELACE "` and `"Ada Lovelace"` share a key; `"Straße"` and `"STRASSE"` share a key because of casefold).
   - `tests/core/test_fakes.py`: `test_memory_store_records_lists_and_deletes`, `test_memory_store_finds_or_creates_by_name_key`, `test_memory_store_failure_switches_raise`, `test_memory_store_checks_the_schedule_version`, `test_memory_photo_store_round_trips`, `test_photo_ids_are_32_hex_characters`.
5. `chore: add the Dockerfile and README`. Dockerfile:

   ```dockerfile
   FROM python:3.12-slim
   COPY --from=ghcr.io/astral-sh/uv:0.12.5 /uv /bin/uv
   WORKDIR /app
   ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy PYTHONUNBUFFERED=1
   COPY pyproject.toml uv.lock ./
   RUN uv sync --frozen --no-dev --no-install-project
   COPY hat_tricks ./hat_tricks
   RUN uv sync --frozen --no-dev
   ENV PATH="/app/.venv/bin:$PATH" PORT=8080
   CMD exec gunicorn --bind 0.0.0.0:$PORT --workers 1 --threads 8 --timeout 60 'hat_tricks.web:create_app()'
   ```

   The tag `ghcr.io/astral-sh/uv:0.12.5` matches the local `uv --version` and was checked to exist on ghcr.io on 2026-12-10. `.dockerignore` excludes `.venv`, `data`, `tests`, `docs`, `.git`, `.claude`. README: one short section with `uv sync`, `uv run flask --app 'hat_tricks.web:create_app()' run --debug`, `uv run pytest`, `uv run ruff check`, and a pointer to `.env.example`. A checks that `docker build .` succeeds if Docker is available; if not, it says so in its report.

Acceptance criteria: the Next.js files are gone; `uv run pytest` passes (stub modules import cleanly; no test calls a stub); `uv run ruff check` and `uv run ruff format --check` pass; every signature in section 4 is present as written; `git log` shows the image and font files as renames.

## 6. Track B: game logic

Owner of: function bodies in `hat_tricks/schedule.py`, `score.py`, `fmt.py`, `view.py` (types stay as A wrote them); `tests/logic/__init__.py`, `tests/logic/conftest.py`, `tests/logic/decoy_fixture.py`, `tests/logic/test_schedule.py`, `tests/logic/test_score.py`, `tests/logic/test_fmt.py`, `tests/logic/test_view.py`.

Read `port:src/lib/{schedule,score,format,view,time,decoy.fixture}.ts` and their tests fully before starting.

### 6.1 The two rule relaxations

1. `parse_schedule` accepts 0 to 6 hats per shift (duplicates and unknown ids are still errors).
2. Zero-hat shifts ("null shifts"). `shift_state(schedule, now)` is defined as follows. This replaces the TypeScript function and agrees with it on every schedule without zero-hat shifts.
   - Empty schedule: `StandingState(STANDING_HATS)`.
   - The current shift (start <= now < end) exists and has at least one hat: `OnState(hats, ends_at=current.end, next_ends_at=<end of the shift right after it, whatever its hats, or None>)`.
   - Otherwise (no current shift, or the current shift has no hats): let `upcoming` be the first shift with `start >= now` and at least one hat. If there is one, `OffState(next_starts_at=upcoming.start)`; if not, `DoneState()`.

   Consequences, all of which get tests: during a zero-hat shift the page says "No hats can be stolen right now. Next shift starts at <start of the next shift with hats>."; before the first shift, leading zero-hat shifts are skipped when naming the next start; during or before trailing zero-hat shifts, with no later shift that has hats, the state is `done` ("The game is over." and all six per-hat leaderboards), even though the schedule's last end has not passed; `stealable_hats` returns `()` during a zero-hat shift; `is_off_shift` is true for every hat during a zero-hat shift; the "shift after that" line in the on state names the following shift's end even when the following shift has no hats.

   Zero-hat shifts do not count for scoring. `shift_changes_between` collects the start and end instants of shifts that have at least one hat, and ignores zero-hat shifts. An instant where a shift with hats meets a zero-hat shift still counts, because it is a boundary of the shift with hats. So a zero-hat shift between two shifts with hats scores like a gap between them, a run of zero-hat shifts adds no changes in its middle, and trailing zero-hat shifts add nothing after the last shift with hats (the page says "The game is over." by then). On schedules with no zero-hat shifts this gives the TS result.

`next_shift` keeps its TypeScript meaning (first shift with start >= now, regardless of hats). `is_off_shift(schedule, hat_id, at)` is `hat_id not in stealable_hats(schedule, at)`.

`add_shift` ports `addShift` from `port:src/app/admin/ScheduleEditor.tsx`: append a row whose start is `draft.end` and whose hats are empty, and move `draft.end` later by the last shift's length (or leave it unchanged if `draft.end` or the last row's start does not parse). `draft_to_json` ports `draftToJson`, including the error texts `shift N needs a date and time`, `the last shift's end needs a date and time`, `two shifts start at the same time`, sorting rows by start, and the final `parse_schedule` check.

`rank_tallies` sorts by points descending, then steals descending, then `name.casefold()`, then `name`.

`format_shift_time` and `format_clock_time` build the label by hand from the Pacific-converted datetime (weekday from a fixed list `Mon` to `Sun`, hour 1 to 12 without padding, minutes and seconds padded to two digits, `AM` or `PM`), so the output does not depend on the system locale.

`preview_overrides` ports `previewOverrides`: `None` when `app_env == "production"` or there is no `schedule` parameter; `now` from `parse_iso_instant`, dropped when invalid; `steals` and `names` parsed as in the TS, dropping entries with an unknown hat id, a non-string user id or an invalid time.

### 6.2 Tests to write first

`tests/logic/decoy_fixture.py`: port `port:src/lib/decoy.fixture.ts` (`DECOY_SHIFTS`, `DECOY_JSON`, same blocks and hat rotation). Keep its header comment that it must never be edited to resemble the event's schedule.

`tests/logic/test_schedule.py`, one for one from `port:src/lib/schedule.test.ts`:

- `TestParseSchedule`: `test_parses_a_two_shift_value`, `test_treats_absent_and_blank_values_as_an_empty_schedule`, `test_ignores_unknown_keys_on_an_entry`, `test_accepts_a_valid_leap_day`, `test_rejects_malformed_json`, `test_rejects_a_non_array_top_level`, `test_rejects_an_entry_that_is_not_an_object`, `test_rejects_an_unknown_hat_id_and_names_it`, `test_rejects_overlapping_gapped_and_out_of_order_shifts`, `test_rejects_end_equal_to_start`, `test_rejects_timestamps_without_an_offset`, `test_rejects_calendar_invalid_timestamps_and_out_of_range_offsets`, `test_names_the_failing_entry_by_its_1_based_position`.
  - Changed: the TS case "rejects three hats, no hats, and duplicate hats" becomes three cases: `test_rejects_duplicate_hats`, `test_accepts_a_shift_with_no_hats`, `test_accepts_three_to_six_hats_on_one_shift`.
- `TestCurrentShiftAndNextShift`: `test_finds_the_shift_containing_now`, `test_returns_null_before_the_first_shift_and_after_the_last`, `test_counts_a_shift_s_exact_start_as_current`, `test_treats_an_exact_end_that_is_the_next_start_as_the_next_shift`, `test_returns_null_at_the_last_end`, `test_finds_the_first_shift_starting_at_or_after_now`.
- `TestShiftState`: `test_is_a_standing_tricorn_shift_for_an_empty_schedule`, `test_is_on_with_the_next_shift_s_end`, `test_is_on_with_no_next_shift_in_the_last_shift`, `test_is_off_before_the_first_shift`, `test_is_done_at_and_after_the_last_end`.
  - New, for zero-hat shifts, using a schedule of 10:00 to 11:00 wizard, 11:00 to 12:00 no hats, 12:00 to 13:00 crown, 13:00 to 14:00 no hats: `test_is_off_during_a_zero_hat_shift_naming_the_next_shift_with_hats` (at 11:30, off with next start 12:00), `test_is_off_at_the_exact_start_of_a_zero_hat_shift` (at 11:00), `test_is_done_during_a_trailing_zero_hat_shift` (at 13:30), `test_is_on_with_the_following_zero_hat_shift_s_end` (at 10:30, next_ends_at 12:00), `test_skips_leading_zero_hat_shifts_when_naming_the_next_start` (schedule starting with a zero-hat shift 09:00 to 10:00; at 08:00 and at 09:30, off with next start 10:00), `test_is_done_when_no_shift_has_hats`.
- `TestStealableHats` (new): `test_is_the_standing_tricorn_for_an_empty_schedule`, `test_is_the_current_shift_s_hats`, `test_is_empty_during_a_zero_hat_shift`, `test_is_empty_between_and_after_shifts`, `test_is_off_shift_is_the_negation`.
- `TestShiftChangesBetween`: `test_counts_a_shared_instant_between_back_to_back_shifts_once`, `test_excludes_from_and_includes_to_by_default`, `test_can_close_from_and_open_to`, `test_can_close_both_ends`, `test_returns_nothing_when_from_is_after_to_or_the_schedule_is_empty`. New: `test_ignores_the_boundaries_of_zero_hat_shifts` (10 to 11 wizard, 11 to 12 no hats, 12 to 13 no hats, 13 to 14 crown, 14 to 15 no hats; closed bounds over the whole day give 10:00, 11:00, 13:00, 14:00).
- `TestTheDecoyWeekend`: `test_parses_to_23_shifts`, `test_has_24_shift_changes_across_the_weekend`, `test_is_on_the_overnight_shift_at_sat_03_00`, `test_is_off_before_the_first_shift_on_friday`, `test_is_on_the_last_shift_at_sun_12_50_and_done_at_sun_13_00`, `test_rotates_the_hats_and_puts_two_hats_on_every_third_shift`.
- `TestDrafts` (new; ported from the save-schedule cases in `port:src/app/admin/actions.test.ts` and from `addShift`): `test_saves_shifts_in_time_order_each_ending_at_the_next_start` (the same draft and expected JSON as the TS action test, compared as parsed JSON), `test_rejects_a_row_without_a_start` (`shift 1 needs`), `test_rejects_a_missing_end` (`the last shift's end needs`), `test_rejects_two_rows_with_the_same_start`, `test_rejects_an_end_before_the_last_start` (`end must be after start`), `test_rejects_an_unknown_hat` (`unknown hat`), `test_accepts_a_row_with_no_hats` (replaces the TS case that expected `hats must not be empty`), `test_clears_with_an_empty_draft` (`"[]"`), `test_draft_from_schedule_round_trips_through_draft_to_json`, `test_add_shift_continues_from_the_last_end_with_the_same_length`, `test_add_shift_appends_a_row_when_times_do_not_parse`.

`tests/logic/test_score.py`, one for one from `port:src/lib/score.test.ts` (`NO_GRACE` becomes `grace=timedelta(0)`):

- `TestScoreHats`: `test_returns_empty_tallies_when_there_are_no_steals`, `test_gives_theft_points_for_a_steal_with_no_changes_after_it`, `test_gives_1_3_5_for_three_changes_held_through`, `test_restarts_the_streak_when_the_hat_changes_hands_and_comes_back`, `test_gives_a_change_at_the_instant_of_a_steal_to_the_new_thief`, `test_counts_a_change_at_exactly_now_for_the_current_holder`, `test_never_counts_one_change_for_two_holders`, `test_keeps_two_hats_separate_per_hat_and_summed_overall`, `test_ignores_steals_after_now`, `test_scores_a_steal_inside_the_grace_window_from_the_shift_change`, `test_moves_only_the_first_steal_of_a_hat_back_to_a_change`.
  - New, on the schedule 10 to 11 wizard, 11 to 12 no hats, 12 to 13 no hats, 13 to 14 crown, 14 to 15 no hats: `test_scores_a_zero_hat_shift_like_a_gap_between_shifts` (wizard stolen 10:30, now 13:30: changes 11:00 and 13:00 count, 12:00 does not; 5 + 4 = 9 points), `test_adds_nothing_for_trailing_zero_hat_shifts` (crown stolen 13:30, now 15:30: only 14:00 counts; 6 points), `test_scores_a_steal_made_during_a_zero_hat_shift` (wizard stolen 11:30, now 11:45: 5 points, because scoring does not check whether the hat was on shift).
- `TestRankTallies`: `test_orders_by_points_then_steals_then_name`, `test_shares_a_rank_on_equal_points_and_steals_then_skips_to_the_position`, `test_falls_back_to_unknown_for_a_missing_name`.
- `TestLastSteals`: `test_takes_the_latest_steal_per_hat_ignoring_the_future`, `test_breaks_ties_by_input_order_and_keeps_the_recorded_time`.
- `TestTheDecoyWeekend`: `test_scores_a_friday_steal_through_four_changes`, `test_scores_a_sunday_steal_through_the_20_minute_shifts`, `test_sums_both_thieves_in_the_overall_table`.

`tests/logic/test_fmt.py`, from the format blocks of `port:src/lib/view.test.ts`:

- `TestFormatShiftTime`: `test_formats_a_pacific_instant_as_a_short_weekday_and_time`, `test_accepts_a_date_as_well_as_a_string`, `test_uses_plain_spaces_only`.
- `TestFormatClockTime`: `test_adds_seconds`, `test_uses_plain_spaces_only`.
- New: `test_formats_midnight_and_noon` (`12:00 AM`, `12:00 PM`), `test_formats_summer_times_in_pdt`.

`tests/logic/test_view.py`, one for one from the rest of `port:src/lib/view.test.ts` (`JSON.stringify(view)` becomes `view_to_json(view)`; `vi.fn()` becomes a list that the callback appends to):

- `TestBuildHatTricksView`: `test_reports_the_server_time`, `test_shows_the_on_shift_hat_with_its_art_and_photo`, `test_names_the_following_shift_s_end_in_the_next_line`, `test_has_no_next_line_in_the_last_shift`, `test_keeps_hats_that_are_not_on_shift_out_of_the_on_state_view`, `test_keeps_every_hat_out_of_the_off_state_view`, `test_lists_all_six_hats_once_the_weekend_is_done`, `test_falls_back_to_the_standing_tricorn_when_the_schedule_does_not_parse`, `test_shows_only_the_standing_tricorn_when_the_schedule_is_unset`, `test_names_the_last_thief_of_a_hat`, `test_has_no_last_thief_for_a_hat_nobody_has_stolen`, `test_ranks_the_per_hat_leaderboard`.
  - New, with a zero-hat shift 11:00 to 12:00 between wizard and crown shifts: `test_renders_a_zero_hat_current_shift_as_off_with_the_next_shift_that_has_hats`, `test_keeps_every_hat_out_of_a_zero_hat_shift_s_view` (same secret list as the off-state test), `test_renders_a_trailing_zero_hat_shift_as_done`.
- `TestBuildHatTricksViewOnTheDecoyWeekend`: `test_is_off_before_the_first_shift_and_names_no_hat`, `test_reads_the_short_sunday_shifts`.
- `TestPreviewOverrides`: `test_is_off_in_production`, `test_is_on_in_preview_and_in_local_development`, `test_ignores_every_parameter_without_a_schedule`, `test_returns_only_the_schedule_when_nothing_else_is_given`, `test_takes_the_first_value_of_a_repeated_parameter`, `test_takes_a_valid_now_and_drops_an_invalid_one`, `test_parses_steals_and_names`, `test_drops_steals_with_an_unknown_hat_id_or_an_invalid_time`, `test_gives_an_empty_list_for_malformed_steals_and_an_empty_map_for_malformed_names`, `test_gives_an_empty_map_when_names_is_missing`, `test_leaves_data_unset_when_no_steals_parameter_is_given`.
- `TestBuildRecentSteals` (new): `test_lists_newest_first_up_to_the_limit`, `test_skips_steals_after_now`, `test_uses_the_photo_url_when_there_is_a_photo`, `test_uses_the_hat_art_when_there_is_no_photo`, `test_uses_public_names`.

### 6.3 Commit boundaries

Each milestone is merged onto `python` by the orchestrator as soon as it is green, so Track D can rebase onto it. Order:

1. `feat: port schedule parsing and shift state with zero-hat shifts` with `tests/logic/test_schedule.py` (without `TestDrafts`) and the decoy fixture.
2. `feat: port time labels` with `tests/logic/test_fmt.py`.
3. `feat: port scoring and leaderboard ranking` with `tests/logic/test_score.py` (the view needs it).
4. `feat: port the public view model and preview overrides` with `tests/logic/test_view.py`.
5. `feat: add schedule drafts for the editor` with `TestDrafts`.

Acceptance criteria: every TS case in the four test files has a Python counterpart with the name rule from section 1, except the cases this section says were changed; all new cases above exist; `uv run pytest` and ruff pass; no function signature from section 4 changed.

## 7. Track C: storage and photos

Owner of: `hat_tricks/store/__init__.py` (factory body), `hat_tricks/store/schema.py`, `hat_tricks/store/sql.py`; `hat_tricks/photos/__init__.py` (factory body), `hat_tricks/photos/disk.py`, `hat_tricks/photos/gcs.py`; `tests/store/__init__.py`, `tests/store/conftest.py`, `tests/store/test_store_contract.py`, `tests/store/test_store_sql.py`, `tests/store/test_photos.py`.

### 7.1 Schema (`store/schema.py`, SQLAlchemy Core)

One `MetaData` with three tables. Table names match the TS schema. The app expects a new, empty database; it does not migrate the TS app's tables (section 10).

- `person`: `id` String(36) primary key; `name` Text not null; `name_key` Text not null unique; `created_at` UtcDateTime not null.
- `hat_steals`: `id` String(36) primary key; `hat_id` String(16) not null with a check constraint `hat_id IN (<HAT_IDS>)`; `person_id` String(36) not null, foreign key to `person.id` with `ON DELETE CASCADE`; `stolen_at` UtcDateTime not null; `recorded_by` Text nullable; `photo_id` String(32) nullable; `created_at` UtcDateTime not null; index `hat_steals_hat_stolen_at_idx` on (`hat_id`, `stolen_at`).
- `hat_schedule`: `id` Integer primary key with check `id = 1`; `shifts` Text not null; `version` Integer not null; `updated_by` Text nullable; `updated_at` UtcDateTime not null.

`UtcDateTime` is a `TypeDecorator` over `DateTime(timezone=True)` that refuses naive values, stores UTC, and returns aware UTC datetimes on both SQLite and Postgres. `created_at` and `updated_at` are set in Python with `utc_now()`, not by a server default, so ordering ties are rare and testable.

### 7.2 Engines and the store (`store/sql.py`)

- `SqlHatStore(engine, schedule_override: str | None = None)` implements `HatStore`.
- SQLite engine: `create_engine(f"sqlite:///{path}")`. A `connect` event sets `PRAGMA journal_mode=WAL`, `PRAGMA busy_timeout=5000`, `PRAGMA foreign_keys=ON`, and sets the pysqlite connection's `isolation_level = None`; a `begin` event emits `BEGIN IMMEDIATE`. This is the SQLAlchemy documented recipe, and it makes each write transaction take the write lock at the start, so two writers wait for each other instead of failing on a lock upgrade.
- Postgres engine: `create_engine(url, pool_pre_ping=True, pool_size=5, max_overflow=5)`.
- Schema creation: `open_store` calls `metadata.create_all` inside a transaction. On Postgres it first runs `SELECT pg_advisory_xact_lock(727274)` in that transaction so two instances starting together do not race.
- `find_or_create_person`: validate, then `INSERT ... ON CONFLICT (name_key) DO NOTHING` (dialect `insert` from `sqlalchemy.dialects.sqlite` or `.postgresql`, picked by `engine.dialect.name`), then `SELECT` by `name_key`.
- `save_schedule`: if an override is set, return False. Otherwise in one transaction: `UPDATE hat_schedule SET shifts, version = version + 1, updated_by, updated_at WHERE id = 1 AND version = :expected`; if one row changed, return True. If none changed and `expected == 0`, `INSERT (id=1, version=1, ...) ON CONFLICT (id) DO NOTHING` and return whether a row was inserted. Otherwise False. This fixes a TS behavior where a first save succeeded with any expected version.
- `load_schedule`: override gives `StoredSchedule(override, 0)`; no row gives `StoredSchedule(None, 0)`.
- `load_steals` and `list_steal_log` join `person` and order as stated in section 4.7.

### 7.3 Photos

- `DiskPhotoStore(root: str | Path)`: files at `<root>/<id>.jpg`; directory created on first `put`; writes go to a temporary file in the same directory followed by `os.replace`.
- `GcsPhotoStore(bucket: str, client: object | None = None)`: object name `photos/<id>.jpg`; `put` calls `blob.upload_from_string(data, content_type="image/jpeg")`; `get` calls `blob.download_as_bytes()` and maps `google.api_core.exceptions.NotFound` to `None`; `delete` ignores `NotFound`. With `client=None` it creates `google.cloud.storage.Client()` on first use, so importing and constructing need no credentials.
- Both raise `ValueError` for ids that fail `is_photo_id`, before touching disk or network.

### 7.4 Tests to write first

`tests/store/test_store_contract.py`, parametrized over a `store` fixture with three params: `memory` (`MemoryHatStore`), `sqlite` (`SqlHatStore` on a file in `tmp_path`), and `postgres` (skipped unless `HAT_TRICKS_TEST_DATABASE_URL` is set; each test uses a fresh schema). Cases ported from `port:src/lib/store/file.test.ts`, keeping names where the behavior carries over:

- `test_is_empty_when_the_database_is_new`
- `test_creates_the_file_and_its_directory_on_the_first_write` (SQLite only: `sqlite_path` in a missing nested directory)
- `test_records_lists_and_deletes_steals` (as the TS case, with people created by `find_or_create_person`; the TS check of the `Someone` fallback for a blank name is dropped, because blank names are refused, and `public_name` keeps its unit test in `tests/core/`)
- `test_saves_the_schedule_with_a_version_check`
- `test_uses_the_override_schedule_and_refuses_to_replace_it`
- New: `test_records_the_photo_id`, `test_delete_returns_the_deleted_row`, `test_delete_of_a_missing_id_returns_none`, `test_finds_an_existing_person_by_name_key`, `test_keeps_the_first_spelling_as_the_display_name`, `test_refuses_blank_and_overlong_names`, `test_lists_people_sorted_by_name`, `test_refuses_a_first_save_with_a_nonzero_expected_version`, `test_returns_aware_utc_datetimes`, `test_orders_equal_stolen_at_by_creation`.

`tests/store/test_store_sql.py` (SQLite file in `tmp_path`):

- `test_two_writers_keep_every_steal` (two `SqlHatStore` instances with separate engines on the same file, one thread each, 25 steals each; 50 rows afterwards). This is the only concurrency test.
- `test_rejects_an_unknown_hat_id_at_the_database` (direct insert of `"beanie"` raises `IntegrityError`)
- `test_deleting_a_person_deletes_their_steals`
- `test_open_store_picks_postgres_for_a_database_url` (only checks the dialect of the engine built for a `postgres://` URL, with `create_all` patched out; no server needed)

The `postgres` parameter of the contract tests runs only when `HAT_TRICKS_TEST_DATABASE_URL` is set, and is skipped otherwise.

`tests/store/test_photos.py`:

- Disk: `test_disk_round_trips_a_photo`, `test_disk_returns_none_for_a_missing_photo`, `test_disk_delete_ignores_a_missing_photo`, `test_disk_creates_its_directory`, `test_disk_refuses_a_bad_id` (`"../x"`, `"ABC"`, 31 and 33 hex characters).
- GCS with a fake client (`FakeClient`, `FakeBucket`, `FakeBlob` defined in the test file, raising `google.api_core.exceptions.NotFound`), two tests: `test_gcs_round_trips_a_photo_under_the_photos_prefix` (object name `photos/<id>.jpg`, content type `image/jpeg`, `get` returns the bytes), `test_gcs_handles_a_missing_photo` (`get` returns `None`, `delete` raises nothing).
- Factory: `test_open_photo_store_picks_gcs_when_a_bucket_is_set`, `test_open_photo_store_defaults_to_disk`.

### 7.5 Commit boundaries

1. `feat: add the SQLAlchemy schema and SQLite store` (schema, `sql.py`, contract tests on memory and SQLite).
2. `test: cover two concurrent SQLite writers` (plus any fixes).
3. `feat: add Postgres support to the store factory`.
4. `feat: add disk and GCS photo stores`.

Acceptance criteria: contract tests pass for `memory` and `sqlite`, and for `postgres` when the orchestrator provides a database (optional before the deadline); the two-writer test passes ten runs in a row (run it in a shell loop and report the result); no network access is needed by any test.

## 8. Track D: Flask web app

Owner of: everything under `hat_tricks/web/` except the stub A wrote (D replaces it), `hat_tricks/static/css/`, `hat_tricks/static/js/`, `tests/web/`. Optional split: D1 owns `web/__init__.py`, `web/config.py`, `web/public.py`, `web/report.py`, `web/imaging.py`, `web/photos.py`, `templates/base.html`, `templates/index.html`, `templates/report.html`, `templates/_macros.html`, `static/css/site.css`, `static/js/clock.js`, `static/js/report.js`, and the matching tests; D2 owns `web/auth.py`, `web/admin.py`, `templates/admin/*.html`, `static/css/admin.css`, and the admin tests. D1 commits first the app factory, placeholder files for all three blueprints (including `web/admin.py` with an empty `bp`, which D2 then owns), and the base classes in `site.css` (tokens, reset, fonts, container, headings, button, field). D2 starts only after that commit. D1 owns `tests/web/conftest.py`; D2 puts admin-only fixtures in `tests/web/admin/conftest.py` and its tests in `tests/web/admin/`.

### 8.1 App structure

- `create_app` (signature in 4.10): reads `Settings.from_env(os.environ)` when none is given; sets `SECRET_KEY`, `MAX_CONTENT_LENGTH = max_photo_bytes + 256 KiB`, `SESSION_COOKIE_SAMESITE = "Lax"`, `SESSION_COOKIE_SECURE = app_env == "production"`, `PERMANENT_SESSION_LIFETIME = 14 days`; opens the store and photo store with the factories from 4.9 unless given; stores `store`, `photos`, `clock`, `settings` in `app.extensions["hat_tricks"]`; registers blueprints `public`, `report`, `admin`; sets `static_folder` to `hat_tricks/static` with `static_url_path="/static"`; adds a route `/images/<path:filename>` serving from `hat_tricks/static/images`, so hat art keeps its `/images/hat-tricks/<id>.svg` URL.
- Templates in `hat_tricks/web/templates`, Jinja autoescape on (Flask default for `.html`).
- `base.html`: `<html lang="en">`, title `Hat Tricks`, meta description `A hat trick is when you trick someone and take their hat.`, viewport meta, `site.css`, flash message area.
- Logging: a schedule parse error is logged with `app.logger.error("hat_schedule: %s", error)`.

### 8.2 Public blueprint (`/`, `/photos/<id>.jpg`)

- `GET /`: port of `port:src/app/page.tsx`. `now = overrides.now or clock()`; with `preview_overrides(request.args.to_dict(flat=False), settings.app_env)` set, the schedule comes from the override and, when the override has data, steals and names come from it; otherwise from the store. Builds `build_hat_tricks_view` and `build_recent_steals`. In preview mode with data, recent steals are built from the override steals (as `StealLogRow`s with no photo and `recorded_by=None`); in preview mode without data, from the store.
- Page content in order: stack image, `Hat Tricks` title, intro line, a "Report a steal" link styled as the primary button (to `/report`), flash messages, "On shift now" section, clock section, "Leaderboards" section with the scoring line, "Recent steals" section, "Rules" section. The texts of the existing sections are copied from `page.tsx`, `HatCard.tsx`, `HatClock.tsx`, `Leaderboard.tsx`, `Rules.tsx`.
- "Recent steals" is `<section id="recent-steals">`: a list of up to 12 items, each with a square thumbnail (`<img loading="lazy">` from `RecentStealView.image`, linking to the full photo when `has_photo`), the thief name, the hat name and the time label. With none: "No steals yet."
- Clock: `<div id="hat-clock" data-now-iso="..." data-refresh-at="...">` holding the server-rendered label, "This shift ends at ..." and the next line. `refresh_at` is `ends_at` when on, `next_starts_at` when off, absent otherwise. `static/js/clock.js` (deferred) ports `HatClock`: computes the offset between `data-now-iso` and `Date.now()`, updates the label every second with `Intl.DateTimeFormat("en-US", {timeZone: "America/Los_Angeles", weekday: "short", hour: "numeric", minute: "2-digit", second: "2-digit", hour12: true})` and the same normalization as `format.ts`; refreshes the page content once when the corrected time passes `data-refresh-at`, and every 60 seconds while `document.visibilityState === "visible"`. A refresh does not reload the page. It runs `fetch(location.href, {headers: {"X-Requested-With": "refresh"}})`, parses the response with `DOMParser`, and replaces the elements `#on-shift`, `#hat-clock`, `#leaderboards` and `#recent-steals` with their new versions (about 15 lines). The rules section is not touched, so open rule `<details>` stay open and the scroll position stays. After a swap, the script reads `data-now-iso` and `data-refresh-at` again from the new `#hat-clock`. It keeps the last `data-refresh-at` it refreshed for in a variable and does not refresh twice for the same value. A failed fetch is ignored until the next minute. The page template gives the four sections those ids.
- The page sends the browser only the on-shift hats, the current shift's end and the following shift's end. It never includes the schedule.
- `GET /photos/<photo_id>.jpg`: 404 unless `is_photo_id` and the store has it; otherwise the bytes with `Content-Type: image/jpeg` and `Cache-Control: public, max-age=31536000, immutable`.

### 8.3 Report blueprint (`/report`)

- `GET /report`: form with `enctype="multipart/form-data"`. Fields:
  - `hat`: radio buttons with hat art and name for all six hats; hats in `stealable_hats(schedule, now)` first (in `HAT_IDS` order) with an "On shift" badge, then the others in `HAT_IDS` order; none preselected; required.
  - `thief`: text, label "Who stole it", required, `maxlength=60`, `autocomplete="off"`.
  - `reporter`: text, label "Your name", placeholder "Same as the thief", prefilled from the `hat_tricks_name` cookie, `maxlength=60`.
  - `photo`: `<input type="file" name="photo" accept="image/*" capture="environment" required>`, with an `<img>` preview area.
  - Submit button "Report steal".
- `static/js/report.js`: on file change, show a preview with `URL.createObjectURL`; on submit, disable the button and change its text to "Uploading…". Nothing else.
- `POST /report`, checks in this order, each failure re-rendering the form with status 400, the entered text values kept, and one message:
  - unknown hat: "Pick which hat was stolen."
  - blank thief after `normalize_name`: "Say who stole it."
  - thief or reporter longer than `NAME_MAX`: "Names can be at most 60 characters."
  - no file or empty file: "Add a photo of the steal."
  - file larger than `max_photo_bytes`: "That photo is larger than 10 MB." (a 413 from `MAX_CONTENT_LENGTH` renders the same message through an error handler)
  - Pillow cannot open it: "That file isn't a photo we can read."
- Processing in `web/imaging.py`, `def process_photo(data: bytes) -> bytes`: call `pillow_heif.register_heif_opener()` once at import; set `Image.MAX_IMAGE_PIXELS = 40_000_000`; run `Image.open` and `img.load()` inside `with warnings.catch_warnings(): warnings.simplefilter("error", Image.DecompressionBombWarning)`, so an image above the limit raises the warning as an exception and one above twice the limit raises `DecompressionBombError`; both are validation failures with the "isn't a photo we can read" message; then `ImageOps.exif_transpose`, `convert("RGB")` (flattening alpha onto white), `thumbnail((1600, 1600), Image.Resampling.LANCZOS)`, save as JPEG with `quality=80`, `optimize=True`, and no `exif` or `icc_profile` arguments, so metadata is dropped.
- On success: `photo_id = photos.put(jpeg)`; then, inside `try`, `person = store.find_or_create_person(thief)`; `reporter = normalize_name(reporter) or person.name`; `store.record_steal(Steal(hat, person.id, clock()), recorded_by=reporter, photo_id=photo_id)`; if either store call raises, `photos.delete(photo_id)` is called and the exception is re-raised (the user sees the 500 page and no photo is left without a steal); after that, set cookie `hat_tricks_name` to the reporter name (the entered reporter name, or the thief's name when it was left blank) (max age 365 days, `SameSite=Lax`, `HttpOnly`, `Secure` in production); flash "Thanks. {person.name} stole the {hat name}." (see section 10 for the wording); redirect 303 to `/`. Off-shift reports are recorded the same way; the admin log flags them.

### 8.4 Admin blueprint (`/admin`)

- `web/auth.py`: `token_matches(given: str | None, expected: str | None) -> bool` using `hmac.compare_digest` on UTF-8 bytes; false when either is empty or None. Sign-in stores `session["admin"] = sha256(token).hexdigest()` and `session.permanent = True`. `is_admin()` is true when `HAT_TRICKS_ADMIN_TOKEN` is set and `hmac.compare_digest(session.get("admin", ""), sha256(current_token).hexdigest())`, so changing the token signs everyone out.
- `GET /admin/sign-in`, `POST /admin/sign-in` (error "That's not the admin token."; closed text "The admin tool is closed: HAT_TRICKS_ADMIN_TOKEN is not set." when unset, and POST refused), `POST /admin/sign-out` (clears the session key, redirects to `/`).
- Every other admin route: a GET without access redirects to `/admin/sign-in`; a POST without access flashes "You're not signed in. Reload." and redirects to `/admin/sign-in` without writing anything.
- `GET /admin`: port of `port:src/app/admin/page.tsx`, with the sections "Record a steal", "Steals (N)", "Shift schedule", and the sign-out button. Admin pages carry `<meta name="robots" content="noindex, nofollow">`.
- Record form (`POST /admin/steals`): hat radios for all six with the "On shift" badge (as in `StealForm.tsx`), none preselected; `thief` text input with `list="known-people"` and a `<datalist id="known-people">` of `store.list_people()` names; `stolen_at` as an optional `datetime-local` input labelled "When (Pacific), leave blank for now". Validation and messages port `recordStealAction`: "Pick which hat was stolen.", "Pick who stole it." (blank thief), "That time isn't valid.", "That time is in the future." (more than 60 seconds ahead). On success: the thief is resolved with `find_or_create_person`, as in the report form (there is no person search and no eligibility check); `record_steal(..., recorded_by="admin")`, flash "{name} stole the {hat}.", and, when `is_off_shift` at `stolen_at` against the stored schedule, also flash "The {hat} wasn't on shift at that time. Delete this steal if that's a mistake." If loading or parsing the schedule fails, log it and still report success. Then redirect 303 to `/admin`. Errors re-render `/admin` with status 400, the entered values and the message.
- Steal log: port of `StealLog.tsx`: hat art, thief name, `{hat name} · {time label} · by {recorded_by}`, a thumbnail linking to the photo when there is one, an "Off shift" badge when `is_off_shift(schedule, hat, stolen_at)` against the current schedule (an unreadable schedule counts as empty), and a delete control: `<details><summary>Delete</summary><form method="post" action="/admin/steals/<id>/delete"><button>Yes, delete</button></form></details>`. Empty log: "No steals recorded yet."
- `POST /admin/steals/<id>/delete`: id must match `^[0-9a-f-]{36}$` (case-insensitive) else flash "That steal is gone."; `row = store.delete_steal(id)`; when `row.photo_id`, `photos.delete(row.photo_id)`; flash "Deleted"; redirect 303 to `/admin`.
- Schedule editor (`POST /admin/schedule`), server-rendered with no JavaScript. Form fields: `version` (hidden), `row-<i>-start` (`datetime-local`), `row-<i>-hats` (checkboxes, one per hat, any number), `row-<i>-no-hats` (a checkbox labelled "No hats this shift"), `end` (`datetime-local`, shown when there is at least one row), and a submit value `op` that is `save`, `add`, or `remove-<i>`. `web/admin.py` builds a `ScheduleDraft` from the form. `add` and `remove-<i>` re-render the editor with the changed draft (using `add_shift` for `add`) and do not save. `save` first checks each row: a row with no hats and the "No hats this shift" box unticked fails with "Shift N has no hats. Pick at least one, or tick 'No hats this shift'."; a row with hats and the box ticked fails with "Shift N has hats but is marked 'No hats this shift'.". Then it runs `draft_to_json`; a `ScheduleParseError` re-renders with the message, first letter capitalized; any other failure gives "That schedule couldn't be read. Reload and try again."; a refused save gives "The schedule couldn't be saved: either someone else changed it since you opened this page, or it is set from outside the app. Reload to see the current one."; success flashes "Schedule saved." and redirects to `/admin`. When the editor shows a stored zero-hat shift, its "No hats this shift" box is ticked. Rows added with "Add shift" start with no hats and the box unticked. The intro text is the TS text with the last sentence kept: "Times are Pacific. Each shift runs until the next one starts. Scores recalculate from whatever is saved here. With no shifts, only the pirate tricorn can be stolen, at any time."
- When `settings.schedule_override` is set, the editor shows the schedule read only (rows and hats as text) with the note "The schedule is set by HAT_TRICKS_SCHEDULE and can't be edited here." and no save button.
- When the stored schedule does not parse, show the TS alert text "The saved schedule can't be read, so the public page is treating it as empty. Saving here replaces it."

### 8.5 CSS, fonts, images

`static/css/site.css` reproduces the Tailwind classes in `port:src/app/globals.css`, `port:src/components/*.tsx`, `port:src/components/styles.ts` and `port:src/app/page.tsx` by hand. `static/css/admin.css` does the same for `port:src/app/admin/**`. Points to get right:

- A reset equivalent to Tailwind v4 preflight (box-sizing border-box, zero margins, images `display: block; max-width: 100%; height: auto`, headings inheriting size and weight, form controls inheriting font).
- Tokens on `:root`: `--background: #fffbf2`, `--foreground: #1b1530`, `--ink: #1b1b1b`, `--navy: #173059`, `--meeple: #d8502b`, `--meeple-dark: #b8431f`, `--line: rgba(27, 27, 27, 0.12)`, `--ink-70: rgba(27, 27, 27, 0.7)`. No dark mode (the reference has none).
- `@font-face`: "Bebas Neue" (400), "Space Grotesk" (300 to 700, one variable file), "Space Mono" (400 and 700), "Roboto" (500 to 700), all `font-display: swap`, from `/static/fonts/`. Body font is Space Grotesk; body has `-webkit-font-smoothing: antialiased`.
- Tailwind scale: spacing unit 0.25rem; `text-xs` 0.75rem/1rem, `text-sm` 0.875rem/1.25rem, `text-base` 1rem/1.5rem, `text-lg` 1.125rem/1.75rem, `text-2xl` 1.5rem/2rem, `text-3xl` 1.875rem/2.25rem; `rounded-md` 0.375rem, `rounded-lg` 0.5rem, `rounded-xl` 0.75rem; breakpoints `sm` 40rem and `md` 48rem; `font-medium` 500, `font-semibold` 600; `tracking-wide` 0.025em.
- The content page container: max width 1180px, horizontal padding 2rem, top padding 4rem, bottom 5rem; header max width 820px, margin bottom 2.5rem; h1 `clamp(34px, 5vw, 56px)`; section headings `clamp(24px, 3vw, 34px)`; clock `clamp(32px, 6vw, 52px)` in Bebas Neue.
- New elements (the "Report a steal" button, recent steals, the report form) use the same tokens and the button and field styles from `styles.ts`. Recent steals: a grid of cards, two columns below `sm`, four from `sm`, each with a square `object-fit: cover` thumbnail.

### 8.6 Tests to write first (`tests/web/`)

`tests/web/conftest.py`: fixtures `settings` (test values, `app_env=None`, `admin_token="secret"`), `store` (`MemoryHatStore`), `photos` (`MemoryPhotoStore`), a mutable `clock` fixture defaulting to `2020-01-01T10:30:00-08:00`, `app`, `client`, `admin_client` (signed in), and a helper `jpeg_bytes(size=(3000, 2000), orientation=None, gps=False, mode="RGB", fmt="JPEG")` that builds an image with Pillow (with EXIF orientation and GPS tags when asked). The schedule fixture is the `RAW_SCHEDULE` from `port:src/lib/view.test.ts`. The secrecy tests use a fresh client with no pending flash message, and assert that the page has no flash area content, because a flash such as "Thanks. Ada stole the Spiked crown." would name a hat.

- `test_config.py`: `test_reads_every_variable`, `test_defaults_for_local_development`, `test_production_requires_a_secret_key`, `test_development_makes_a_random_secret_key`, `test_rewrites_postgres_urls_for_psycopg`.
- `test_public.py`:
  - `test_renders_the_on_shift_hat_and_clock` (wizard card, "This shift ends at Wed 11:00 AM", the next line, `data-refresh-at` equal to the 11:00 instant).
  - Secrecy, ported from `view.test.ts` and `page.tsx`: `test_page_keeps_hats_that_are_not_on_shift_out_of_the_on_state_page` (at 10:30 with steals only of the wizard; none of the ids `crown`, `fuzzy`, `tricorn`, `saucer`, `slouch` or their names appear anywhere in the HTML), `test_page_keeps_every_hat_out_of_the_off_state_page` (at 09:30 with no steals; no hat id or hat name and no `/images/hat-tricks/<id>.` path for any of the six hats appears; `stack.svg` is allowed), `test_page_keeps_every_hat_out_of_a_zero_hat_shift`, `test_page_never_contains_other_shift_boundaries` (at 10:30, neither the ISO strings nor the labels of 13:00 and 14:00 appear), `test_recent_steals_are_the_only_place_an_off_shift_hat_appears` (with a past crown steal at 10:10 and now 10:30: after removing the `<section id="recent-steals">` element with `html.parser`, no off-shift hat id or name remains).
  - `test_shows_the_off_state_message`, `test_shows_the_done_state_with_all_six_leaderboards`, `test_shows_the_standing_tricorn_when_no_schedule_is_posted`, `test_shows_not_stolen_yet_and_last_stolen_by`, `test_shows_no_steals_yet_on_an_empty_leaderboard`, `test_copies_the_rules_text_as_written` (each of the four rule bodies from `Rules.tsx` appears, HTML-unescaped, character for character), `test_links_to_the_report_page`, `test_lists_at_most_twelve_recent_steals_newest_first`, `test_recent_steal_without_a_photo_shows_the_hat_art`.
  - Preview: `test_preview_overrides_change_the_schedule_clock_and_steals`, `test_preview_overrides_are_ignored_in_production`, `test_preview_now_is_ignored_without_a_schedule`.
  - `test_serves_hat_art_at_the_old_url`, `test_serves_fonts_and_css`.
- `test_photos_route.py`: `test_serves_a_stored_photo_as_jpeg_with_long_cache`, `test_404_for_a_missing_photo`, `test_404_for_a_malformed_id`.
- `test_imaging.py`: `test_rejects_an_image_in_the_bomb_warning_range` (with `PIL.Image.MAX_IMAGE_PIXELS` patched to 1,000,000, a 1200x1000 image, which is above the limit and below twice the limit, is refused), `test_applies_exif_orientation` (3000x2000 with orientation 6 becomes 1067x1600), `test_resizes_the_long_edge_to_1600`, `test_leaves_small_photos_at_their_size`, `test_strips_exif_and_gps`, `test_converts_png_with_alpha_to_rgb_jpeg`, `test_writes_quality_80_jpeg` (output is JPEG; size is smaller than a quality 95 save of the same image), `test_rejects_bytes_that_are_not_an_image`, `test_rejects_a_decompression_bomb`.
- `test_report.py`: `test_form_lists_on_shift_hats_first_and_marks_them`, `test_form_lists_all_six_hats`, `test_form_prefills_the_reporter_from_the_cookie`, `test_form_has_a_camera_file_input`, `test_records_a_steal_with_a_photo` (store has one steal at the clock time with `photo_id` set, photos store has a JPEG whose long edge is at most 1600), `test_redirects_to_the_public_page_with_a_confirmation`, `test_sets_the_name_cookie`, `test_reporter_defaults_to_the_thief`, `test_finds_an_existing_person_by_normalized_name`, `test_accepts_an_off_shift_report`, `test_rejects_an_unknown_hat`, `test_rejects_a_blank_thief`, `test_rejects_an_overlong_name`, `test_rejects_a_missing_photo`, `test_rejects_a_file_that_is_not_an_image`, `test_rejects_a_photo_over_10_mb`, `test_keeps_entered_values_after_an_error`, `test_stores_nothing_after_an_error`, `test_deletes_the_photo_when_recording_fails` (two cases, with `fail_find_or_create` and with `fail_record_steal` set on the fake store: the request fails with 500, the exception reaches the error handler, `MemoryPhotoStore.photos` is empty and the store has no steal).
- `admin/test_admin_auth.py`: ported from `port:src/lib/admin-auth.test.ts`: `test_accepts_only_the_exact_configured_token`, `test_refuses_everything_when_no_token_is_configured`. New: `test_sign_in_page_says_closed_when_no_token_is_set`, `test_sign_in_post_is_refused_when_no_token_is_set`, `test_wrong_token_shows_an_error`, `test_right_token_signs_in_and_redirects`, `test_changing_the_token_signs_everyone_out`, `test_sign_out_clears_the_session`, `test_admin_redirects_to_sign_in_without_a_session`, `test_refuses_every_admin_post_without_a_session` (ported from the `gating` block: record, delete, schedule; store unchanged).
- `admin/test_admin_steals.py`, ported from `recordStealAction` and `deleteStealAction` cases: `test_records_against_admin_at_now_by_default`, `test_reads_an_entered_time_as_pacific`, `test_warns_but_records_when_the_hat_wasn_t_on_shift`, `test_still_reports_success_if_the_off_shift_check_can_t_read_the_schedule`, `test_rejects_an_unknown_hat`, `test_rejects_a_blank_thief`, `test_rejects_an_invalid_time`, `test_rejects_a_time_in_the_future`. New: `test_creates_a_person_for_a_new_name`, `test_datalist_lists_known_names`, `test_log_flags_off_shift_steals`, `test_log_shows_the_reporter_and_photo`, `test_deletes_a_steal_and_its_photo`, `test_delete_with_a_malformed_id_says_the_steal_is_gone`. The TS "rejects an unknown person" case and the `findThieves` test are dropped, because thieves are now found or created by name and there is no person search.
- `admin/test_admin_schedule.py`, ported from `saveScheduleAction` cases through the form fields: `test_saves_shifts_in_time_order_each_ending_at_the_next_start` (checks the JSON passed to the store and the version), `test_reports_a_refused_save`, `test_rejects_a_row_without_a_start`, `test_rejects_a_missing_end`, `test_rejects_two_rows_with_the_same_start`, `test_rejects_an_end_before_the_last_start`, `test_rejects_an_unknown_hat`, `test_clears_with_an_empty_draft`. Changed: the TS "hats must not be empty" case becomes two cases, `test_refuses_a_row_with_no_hats_unless_marked` and `test_saves_a_shift_marked_no_hats`; also new: `test_refuses_a_row_with_hats_marked_no_hats`, `test_shows_a_stored_zero_hat_shift_as_marked`. The TS "rejects a malformed draft" case becomes `test_rejects_malformed_form_fields` (a non-integer version, a `row-0-hats` value that is not a hat id). New: `test_add_appends_a_row_without_saving`, `test_remove_drops_a_row_without_saving`, `test_editor_is_read_only_with_a_schedule_override`, `test_warns_when_the_saved_schedule_cannot_be_read`.
- `test_integration.py` (after B and C merge): `test_report_flow_end_to_end_on_sqlite_and_disk` (create_app with no injected store, `HAT_TRICKS_DB` and `HAT_TRICKS_PHOTOS_DIR` in `tmp_path`; report, see the steal on `/` and in `/admin`, fetch the photo, delete it as admin, photo gone).

### 8.7 Commit boundaries

Milestones 1 to 4 need only Track A and the fakes. Milestone 5 onward needs B's schedule, fmt and view milestones merged; rebase onto `python` before starting it and after each later B merge.

1. `feat: add settings and the Flask app factory` (config tests, factory, placeholder blueprints, static and image routes, base template, base classes in `site.css`).
2. `feat: add image processing and the photo route`.
3. `feat: add admin sign-in` (auth tests; uses only the fakes and settings).
4. `feat: add the report form validation and clean-up` (the report tests that do not depend on schedule order, written against the fakes; the on-shift ordering test may stay failing until milestone 5 and is marked `xfail(strict=True)` until then).
5. `feat: add the public page and clock script` (public tests, templates, rest of `site.css`, `clock.js`), and remove the `xfail` from milestone 4.
6. `feat: add admin steal recording, log and delete`.
7. `feat: add the server-rendered schedule editor` (needs B's drafts milestone).
8. `test: add the end-to-end report flow on SQLite` (after C has merged).

Acceptance criteria: all tests in 8.6 pass; with `uv run flask --app 'hat_tricks.web:create_app()' run`, the pages load with no JavaScript errors in the browser console and work with JavaScript turned off (except the photo preview and the ticking clock); no hat outside the current shift appears in the HTML of `/` except inside `#recent-steals`.

## 9. Track E: visual check and deploy docs

Owner of: `scripts/visual_check.py`, `deploy/cloud-run.md`, `deploy/vps.md`, `deploy/hat-tricks.service`, and CSS fixes in `hat_tricks/static/css/*.css` after D has merged (E edits CSS only; template changes go back to the orchestrator unless they are class or wrapper changes needed for layout, which E may make and must list in its report). Screenshots go to `./visual/` (gitignored).

### 9.1 Running the reference

Do not install anything inside the `port` worktree. Copy it out:

```sh
rm -rf /tmp/hat-tricks-ref && mkdir /tmp/hat-tricks-ref
git -C /home/jkop/Code/hat-tricks/.claude/worktrees/port archive HEAD | tar -x -C /tmp/hat-tricks-ref
cd /tmp/hat-tricks-ref && pnpm install --frozen-lockfile
HAT_TRICKS_STORE=file HAT_TRICKS_DATA_FILE=/tmp/hat-tricks-ref/.local/data.json \
  HAT_TRICKS_ADMIN_TOKEN=visual pnpm dev --port 3100
```

Run the Flask app on port 5100 with `HAT_TRICKS_DB` and `HAT_TRICKS_PHOTOS_DIR` in a temporary directory and `HAT_TRICKS_ADMIN_TOKEN=visual`. Both apps honor the same preview query (`schedule`, `now`, `steals`, `names`) outside production, so the same URL gives the same state on both.

### 9.2 The script

`scripts/visual_check.py`, run with `uv run --group visual python scripts/visual_check.py --ref http://localhost:3100 --new http://localhost:5100`. It uses Playwright's sync API with `chromium.launch(executable_path=<home>/.cache/ms-playwright/chromium_headless_shell-1248/chrome-headless-shell-linux64/chrome-headless-shell)`. If that binary does not work with the installed Playwright version, run `uv run --group visual playwright install chromium-headless-shell` and drop the `executable_path`.

- States, as preview queries using the view test `RAW_SCHEDULE` and two steals: on (10:30), on with two hats (11:30), off (09:30), done (14:30), standing (empty schedule).
- Pages: `/` for every state; `/admin` on both apps (reference: set the `hat-tricks-admin` cookie to `visual`; Flask: sign in through the form); `/report` and `/admin/sign-in` on Flask only.
- Widths 390 and 1280, full-page screenshots, clock elements masked.
- For each page and width: save the screenshot pair side by side under `./visual/`, and record `document.documentElement.scrollWidth`, failing when it exceeds the viewport width.

There is no computed-style comparison. E compares the screenshot pairs by looking at them, fixes CSS until the remaining differences are only the parts that are new by design (the report button, recent steals, the photo column and off-shift badge in the admin log, the server-rendered editor controls, the datalist thief field) and small font-rendering differences, and lists any remaining difference in its report.

### 9.3 Deploy docs

- `deploy/cloud-run.md`: the `gcloud` commands, in order, for a personal project: enable `run.googleapis.com`, `artifactregistry.googleapis.com`, `secretmanager.googleapis.com`, `storage.googleapis.com`; create an Artifact Registry repository; create the photo bucket with uniform access and public access prevention on; create a service account and grant it `roles/storage.objectUser` on the bucket and `roles/secretmanager.secretAccessor` on the three secrets; create secrets `hat-tricks-database-url` (the Neon URL), `hat-tricks-admin-token`, `hat-tricks-secret-key`; build with `gcloud builds submit --tag ...`; deploy with `gcloud run deploy hat-tricks --image ... --service-account ... --set-env-vars APP_ENV=production,HAT_TRICKS_PHOTOS_BUCKET=<bucket> --set-secrets DATABASE_URL=hat-tricks-database-url:latest,HAT_TRICKS_ADMIN_TOKEN=hat-tricks-admin-token:latest,SECRET_KEY=hat-tricks-secret-key:latest --allow-unauthenticated --max-instances 3`; optional `HAT_TRICKS_SCHEDULE`. For the address `hat-tricks.cupchinski.com`: the domain mapping or load balancer step that the chosen region supports (E checks the current Cloud Run documentation for which regions support domain mappings and writes the commands for one that does), and the Cloudflare DNS record as a CNAME to the target Google gives, set to DNS only. Include how to read logs and how to roll back to a previous revision.
- `deploy/vps.md` and `deploy/hat-tricks.service`: a systemd unit running `uv run --no-dev gunicorn --bind 127.0.0.1:8000 --workers 2 --threads 4 'hat_tricks.web:create_app()'` as a dedicated user with `WorkingDirectory`, an `EnvironmentFile` for the variables, SQLite at `/var/lib/hat-tricks/hat-tricks.db` and photos at `/var/lib/hat-tricks/photos`, `StateDirectory=hat-tricks`, restart on failure; a Caddy example for TLS and `request_body max_size 12MB`; backup command for the SQLite file (`sqlite3 ... ".backup ..."`) and the photos directory.

### 9.4 Commit boundaries

1. `test: add the screenshot comparison script`.
2. `style: match the public page to the reference` and `style: match the admin page to the reference` (one or more commits).
3. `docs: add Cloud Run and VPS deployment notes` (may be done right after A merges, since it only needs the Dockerfile and section 2).

Acceptance criteria: no page has horizontal overflow at 390 px; the visible differences are only the expected ones listed above; screenshot pairs for every state and width exist in `./visual/`; E's report lists the remaining differences, each with a reason.

## 10. Choices this plan made that the spec left open

Decisions for the user (implemented as stated, easy to change):

1. **Scoring across zero-hat shifts (decided by the user in review).** Zero-hat shifts do not count for scoring. Their start and end instants are left out of the shift-change list unless the instant is also a boundary of a shift with hats. A zero-hat shift between two shifts with hats scores like a gap between them, and trailing zero-hat shifts add nothing after "The game is over." Tests: `test_scores_a_zero_hat_shift_like_a_gap_between_shifts`, `test_adds_nothing_for_trailing_zero_hat_shifts`, `test_ignores_the_boundaries_of_zero_hat_shifts`.
2. **Recent steals and secrecy.** The recent steals list shows past steals of hats that are not on shift now (with hat name and photo). The secrecy tests therefore exempt the `#recent-steals` section. Past steals reveal past shifts, not the future schedule.
3. **`pillow-heif` added** as a dependency so HEIC uploads work.
4. **Deleting a steal deletes its photo.** The alternative is to keep the photo file unreferenced.

Other choices, made without asking:

5. A zero-hat current shift with no later shift that has hats renders as `done` ("The game is over.") even though the schedule continues; the spec allows this. Leading zero-hat shifts are skipped when naming the next start. The "shift after that ends at" line names the following shift even when it has no hats.
6. In the admin schedule editor, a row with no hats saves only when its "No hats this shift" box is ticked; otherwise the save fails with a message. This stops an admin who forgot to pick hats from saving a zero-hat shift by mistake (decided by the user in review).
7. The admin record form uses an optional "When (Pacific)" field instead of the TS "It was earlier" toggle, and the schedule editor uses server round trips for add and remove, so the admin needs no JavaScript.
8. Photo storage settings are named `HAT_TRICKS_PHOTOS_DIR` and `HAT_TRICKS_PHOTOS_BUCKET`.
9. The app creates its tables on a new, empty database. It does not migrate tables made by the TS app. Table names are the same as the TS ones, so pointing it at the TS database would fail on the missing `name_key` and `photo_id` columns.
10. The admin session stores a SHA-256 hash of the token, so rotating `HAT_TRICKS_ADMIN_TOKEN` signs everyone out, as the TS cookie did.
11. A first schedule save succeeds only with expected version 0 (the TS Postgres store accepted any version on the first save).
12. The report confirmation reads "Thanks. {thief} stole the {hat}."; the "Report a steal" link is a button under the page intro; "Recent steals" goes between Leaderboards and Rules.
13. The clock script refreshes every 60 seconds and at the shift boundary by fetching the page and replacing the on-shift, clock, leaderboard and recent-steals sections in place, so open rule `<details>` stay open and the scroll position does not move (decided by the user in review).
14. Names longer than 60 characters are rejected. Preview `now` values without an offset are read as UTC.
15. Docker runs one gunicorn worker with eight threads (Cloud Run scales by instances); the VPS unit runs two workers with four threads each.
16. The admin log's off-shift flag is computed at display time against the current schedule, so editing the schedule changes which existing steals are flagged. It is not stored with the steal.
17. There are no CSRF tokens. Admin and session cookies are `SameSite=Lax`, which stops other sites from sending them with cross-site POST requests. The report form is public and needs no session.
18. Removed from the TS store interface: person search (`findPeople`), `eligibleThiefName`, the `email` and `banned` columns, and the `PEOPLE_*` constants. Both the report form and the admin form resolve the thief with `find_or_create_person`, and the admin datalist uses `list_people`.
