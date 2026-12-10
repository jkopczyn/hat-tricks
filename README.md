# Hat Tricks

A hat-stealing minigame for an event. Six physical hats go on shift in turn;
whoever takes one off someone's head reports it with a photo and scores points
for every shift change they hold it through. The public page at `/` shows the
hats on shift, the leaderboards and the recent steals, `/report` takes a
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

The game data can be kept in one of three places. `DATABASE_URL` selects
Postgres. Otherwise `HAT_TRICKS_DATA_BUCKET` selects a single JSON object in
that Google Cloud Storage bucket (named `hat-tricks.json` unless
`HAT_TRICKS_DATA_OBJECT` says otherwise), which lets the app run on Cloud Run
without a database. With neither set, the app uses SQLite.
