# Hat Tricks

A hat-stealing minigame for events, mostly at Lighthaven. A selection of hats go on and off shift for stealability.
Thieves during the right shift can take a selfie of their prize, then score points for the theft, and more for every shift change they hold it through.
The public page at `/` (https://hat-tricks.cupchinski.com/) shows the hats on shift, the leaderboards and the recent steals, `/report` takes a
self-report, and `/admin` is the organiser's tool.

## Running it

```
uv sync
uv run flask --app 'hat_tricks.web:create_app()' run --debug
uv run pytest
uv run ruff check
```

Configuration is all environment variables. Copy `.env.example`, which lists
every one with its default, and edit it. With nothing set the app uses SQLite
at `./data/hat-tricks.db` and keeps photos in `./data/photos`.

A thief who takes a hat while its owner is photographing their own steal can
claim a bonus on the report form. The claim is checked against the time of the
owner's report, then by one Claude call on the photos if `ANTHROPIC_API_KEY` is
set, and finally by the owner, who is asked yes or no on the public page.

The game data can be kept in one of three places. `DATABASE_URL` selects
Postgres. Otherwise `HAT_TRICKS_DATA_BUCKET` selects a single JSON object in
that Google Cloud Storage bucket (named `hat-tricks.json` unless
`HAT_TRICKS_DATA_OBJECT` says otherwise), which lets the app run on Cloud Run
without a database. With neither set, the app uses SQLite.
