# Running Hat Tricks on a VPS

This is the alternative to Cloud Run: one small server, SQLite on disk, photos
in a directory next to it, and Caddy in front for TLS. It suits a single
machine. Two machines cannot share a SQLite file, so use Postgres if the app
ever runs in more than one place.

## 1. The user and the directories

```sh
sudo useradd --system --home /opt/hat-tricks --shell /usr/sbin/nologin hat-tricks
sudo mkdir -p /opt/hat-tricks
sudo chown hat-tricks:hat-tricks /opt/hat-tricks
```

`StateDirectory=hat-tricks` in the unit file creates `/var/lib/hat-tricks` and
gives it to the service user, so there is nothing to create by hand there. The
database goes at `/var/lib/hat-tricks/hat-tricks.db` and the photos at
`/var/lib/hat-tricks/photos`.

## 2. The code and its dependencies

Install `uv` system wide so systemd can run it as `/usr/local/bin/uv`, then
check out the repository into `/opt/hat-tricks` and sync without the
development group.

```sh
curl -LsSf https://astral.sh/uv/install.sh | sudo env UV_INSTALL_DIR=/usr/local/bin sh

sudo -u hat-tricks git clone https://github.com/USER/hat-tricks /opt/hat-tricks
cd /opt/hat-tricks
sudo -u hat-tricks uv sync --frozen --no-dev
```

To update later, pull and sync as the same user, then restart the service.

```sh
cd /opt/hat-tricks
sudo -u hat-tricks git pull
sudo -u hat-tricks uv sync --frozen --no-dev
sudo systemctl restart hat-tricks
```

## 3. The environment file

```sh
sudo install -m 0640 -o root -g hat-tricks /dev/null /etc/hat-tricks.env
sudo tee /etc/hat-tricks.env >/dev/null <<'ENV'
APP_ENV=production
SECRET_KEY=REPLACE_WITH_SECRETS_TOKEN_HEX_32
HAT_TRICKS_ADMIN_TOKEN=REPLACE_WITH_A_LONG_RANDOM_STRING
HAT_TRICKS_DB=/var/lib/hat-tricks/hat-tricks.db
HAT_TRICKS_PHOTOS_DIR=/var/lib/hat-tricks/photos
ENV
```

Generate the two values rather than choosing them:

```sh
python3 -c 'import secrets; print(secrets.token_hex(32))'       # SECRET_KEY
python3 -c 'import secrets; print(secrets.token_urlsafe(32))'   # admin token
```

`APP_ENV=production` turns off the preview query parameters and makes the app
refuse to start without `SECRET_KEY`. Leave `DATABASE_URL` and
`HAT_TRICKS_PHOTOS_BUCKET` unset: with `DATABASE_URL` set the app uses Postgres
instead of the SQLite file, and with a bucket name set it writes photos to
Cloud Storage. Setting `HAT_TRICKS_SCHEDULE` here pins the schedule and makes
the admin editor read only.

Changing this file needs a restart, not a reload:

```sh
sudo systemctl restart hat-tricks
```

## 4. The service

```sh
sudo cp deploy/hat-tricks.service /etc/systemd/system/hat-tricks.service
sudo systemctl daemon-reload
sudo systemctl enable --now hat-tricks
systemctl status hat-tricks
journalctl -u hat-tricks -f
```

The unit runs gunicorn with two workers of four threads each on
`127.0.0.1:8000`, so the app is reachable only through the reverse proxy.
`ProtectSystem=strict` makes the filesystem read only apart from
`/var/lib/hat-tricks` and `/opt/hat-tricks/.venv`, which `uv run` needs to
write to when it checks the environment. Its cache and home go in the state
directory.

## 5. Caddy

Caddy gets the TLS certificate itself. The one setting the app needs is the
request body limit: photos are capped at 10 MB and the rest of the form adds a
little, so 12 MB leaves room.

`/etc/caddy/Caddyfile`:

```
hat-tricks.cupchinski.com {
	encode zstd gzip

	request_body {
		max_size 12MB
	}

	reverse_proxy 127.0.0.1:8000
}
```

```sh
sudo systemctl reload caddy
```

Point `hat-tricks.cupchinski.com` at the server with an A record in Cloudflare,
set to DNS only while Caddy gets its certificate. Turning the proxy on
afterwards works, as long as Cloudflare's own upload limit is above 12 MB on
the plan in use.

## 6. Backups

The database is one file. `sqlite3 .backup` copies it safely while the app is
running; copying the file with `cp` while it is in use can produce a broken
copy.

```sh
sudo -u hat-tricks sqlite3 /var/lib/hat-tricks/hat-tricks.db \
  ".backup '/var/lib/hat-tricks/backup-$(date +%F).db'"

sudo tar -C /var/lib/hat-tricks -czf "/var/lib/hat-tricks/photos-$(date +%F).tar.gz" photos
```

Copy both off the server afterwards. The photos are the part that cannot be
rebuilt; the database holds the steals, the people and the schedule.

To restore, stop the service, put the database file back at
`/var/lib/hat-tricks/hat-tricks.db` and unpack the photos beside it, then start
the service again.
