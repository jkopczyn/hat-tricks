# Hat Tricks: Python rewrite with selfie self-reports

Spec approved by the user on 2026-12-10. Deadline: deployable by 2026-12-13 morning (about 60 hours).

## Why

The TypeScript/Next.js copy on branch `port` (readable in the worktree `.claude/worktrees/port`) is the behavior reference. The user does not want a JavaScript server. The rewrite is Python, server-rendered HTML, with browser JavaScript only where a feature needs it. The first deployment's backlog is in `docs/backlog.md`.

## In scope

1. Port the game logic with identical behavior: `src/lib/{hats,schedule,score,format,view,time}.ts`. Translate every test case in `src/lib/*.test.ts` to pytest first, then write the code to pass. Shift boundaries are Pacific wall-clock times; use `zoneinfo`.
2. Two rule relaxations from the backlog: a shift may list zero hats (a null shift, nothing stealable, nothing scores) and may list any number of hats up to all six. The old "at most two" and "not empty" validations go away. Scoring and the view must handle a shift with zero hats (state `on` with an empty hat list is NOT used; a zero-hat current shift renders like `off` with "next starts at" taken from the next shift that has hats, or `done`). Decide and test the exact rendering in the plan.
3. Public page at `/`: same content as the Next.js page (state header, hat cards for hats on shift, clock, leaderboards overall and per hat, rules as written), plus a "Report a steal" link and a "Recent steals" section (last 12 steals: thumbnail, thief name, hat name, time label). The browser receives only: hats on shift now, current shift end, following shift end. Never the schedule.
4. Self-report flow at `/report`:
   - Form fields: hat (radio with hat art; hats on shift now listed first and marked; all six selectable), "Who stole it" (text), "Your name" (text, defaults to the thief name, prefilled from a cookie after the first report), photo (`<input type="file" accept="image/*" capture="environment">`, required, max 10 MB).
   - Server: validate; open with Pillow, apply EXIF orientation, strip metadata, resize to at most 1600 px on the long edge, save as JPEG quality 80; find-or-create the thief by normalized name (casefold, collapse whitespace; display name is the first spelling seen); record the steal with `stolen_at = now`, `recorded_by` = reporter name, `photo_id`; set the name cookie; redirect to `/` with a confirmation message.
   - Off-shift reports are accepted and recorded, flagged in the admin log, since the rules say they are punished by reversal, which the admin does by deleting.
   - Browser JavaScript: a few lines to preview the chosen photo and disable the submit button while uploading. Nothing else.
5. Photos served at `/photos/<id>.jpg` through the app from a `PhotoStore` with two backends: a directory on disk, and a Google Cloud Storage bucket. Thumbnails may be the full image scaled by CSS for this iteration.
6. Admin at `/admin`, same as the Next.js admin: sign-in with the shared token from `HAT_TRICKS_ADMIN_TOKEN` (constant-time compare; closed when unset), record a steal without a photo (thief as free text with a `<datalist>` of known names; off-shift warning as now), steal log with thumbnail, reporter, off-shift flag, and delete; schedule editor with version check. Session is Flask's signed cookie with `SECRET_KEY`.
7. `HatStore` with the same operations as `src/lib/store/types.ts`, plus photo id on steals and find-or-create person. One SQLAlchemy Core schema; SQLite file (default, `HAT_TRICKS_DB` path) and Postgres (`DATABASE_URL`). Schedule from `HAT_TRICKS_SCHEDULE` env var when set (read-only in the editor), else from the database.
8. Preview overrides from the query string (as `previewOverrides` in the source) disabled when `APP_ENV=production`.
9. Tooling: `uv`, `pyproject.toml`, Flask, SQLAlchemy, Pillow, psycopg[binary], google-cloud-storage, gunicorn; pytest, ruff. `uv run pytest` and `uv run ruff check` must pass. A `Dockerfile` that runs gunicorn. A `deploy/cloud-run.md` with the exact `gcloud` commands and env vars, and a `deploy/vps.md` with a systemd unit for the SQLite-on-disk alternative.
10. Styling: hand-written CSS reproducing the current look (palette tokens ink/navy/meeple/meeple-dark/line, the four fonts in `src/app/fonts`, same layout). Verify with screenshots at 390 px and 1280 px against the Next.js pages run from the `port` worktree; no horizontal overflow at 390 px.
11. The rules text in `src/components/Rules.tsx` is copied as written and never edited.

## Out of scope this iteration

Adding hats mid-game, ransom rules, streak displays and bonuses, mid-selfie bonus, shift-pattern generator, merging misspelled names, rate limiting. Keep hats defined in one module so a table can replace it later.

## Repository layout

The Python app replaces the TypeScript tree at the root of branch `python`. Delete the Next.js files in the first commit. Keep `docs/`, `public/images` (moved to `hat_tricks/static/images`), fonts (moved to `hat_tricks/static/fonts`). Package `hat_tricks/` with modules `hats.py`, `schedule.py`, `score.py`, `fmt.py`, `view.py`, `timeutil.py`, `store/`, `photos/`, `web/` (Flask app factory, blueprints `public`, `report`, `admin`, templates, static). Tests in `tests/`.

## Hosting default

Cloud Run (personal GCP project, to be created by the user) with Neon Postgres and a GCS bucket; address `hat-tricks.cupchinski.com` via a CNAME on Cloudflare (DNS only). Local development: SQLite and `./data/photos`. The code must not assume either host.
