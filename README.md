# fifteen-minutes

A self-hosted tracker for what you do in every 15-minute slot of your waking day, with
reminders on your phone and a dashboard that shows where your time goes and how
productive it was. Runs on your homelab; nothing leaves your network.

- **Log** a slot with one tap: a category button, "Same as before", and an optional note.
- **Day view**: tap two blocks to fill or clear a whole stretch at once.
- **Reminders** every 15 minutes while you're awake, through a self-hosted
  [ntfy](https://ntfy.sh) server, with buttons that log the slot right from the notification.
- **Sleep window** with one-night overrides, so you're never pinged at night.
- **Snooze** for 30 min / 1 h / 2 h / until a time, optionally logging the time as a category.
- **Stats**: productivity score and trend, coverage, time per category, a heatmap of when
  you're productive, and goals ("Deep work at least 20 h a week").
- **Categories** with a score from −2 (waste) to +2 (best work), and **CSV export**.

Built with Python 3.12, FastAPI, SQLAlchemy + Alembic, SQLite and APScheduler. Pages are
rendered on the server; charts are drawn by the app itself, with no chart library or CDN.

## Run it on your homelab

Needs Docker with the Compose plugin.

```bash
git clone https://github.com/lbrcic4219rn/fifteen-minutes.git
cd fifteen-minutes
cp .env.example .env
```

Edit `.env` and set `HOMELAB_HOST` to the address your phone uses to reach the homelab: its
LAN IP (e.g. `192.168.1.20`) or its Tailscale name (e.g. `homelab` or
`homelab.tailnet-name.ts.net`). Then:

```bash
docker compose up -d --build
```

Open `http://<HOMELAB_HOST>:8000`. The database is created and migrated on first start.

Two containers run:

| Service | Port | What it is |
|---|---|---|
| `app` | `APP_PORT` (8000) | The tracker |
| `ntfy` | `NTFY_PORT` (8080) | The notification server your phone subscribes to |

Data lives in the Docker volumes `app-data` (the SQLite database) and `ntfy-cache`.

## Phone setup

1. **Reach the homelab.** At home, being on the same Wi-Fi is enough. Away from home,
   install [Tailscale](https://tailscale.com) on the phone and the homelab and use the
   Tailscale name as `HOMELAB_HOST`.
2. **Add the app to your home screen.** Open `http://<HOMELAB_HOST>:8000` in Safari (iPhone)
   or Chrome (Android) → Share / menu → **Add to Home Screen**. It opens full-screen like an app.
3. **Install the ntfy app** ([iPhone](https://apps.apple.com/app/ntfy/id1625396347),
   [Android](https://play.google.com/store/apps/details?id=io.heckel.ntfy)). In its settings, set
   the default server to `http://<HOMELAB_HOST>:8080`, then subscribe to the topic
   `fifteen-minutes`. Use the ntfy port here, not the app's port.
4. In the tracker, go to **Settings → Send test notification**.

Reminders come at :00, :15, :30 and :45 and ask about the 15 minutes that just ended. They
are skipped while you sleep, while snoozed, and when the slot is already logged. Long-press
(iPhone) or expand (Android) a notification to see its buttons: "↻ same as before" and
your two most-used categories. Tapping one logs the slot without opening anything.

### iPhone: notifications while the ntfy app is closed

Android keeps a direct connection to your ntfy server, so reminders arrive any time.

iOS only delivers notifications to closed apps through Apple's push service, which your
homelab can't reach directly. With the default setup (fully local), **an iPhone only shows
reminders while the ntfy app is open**. Your options:

- **Keep it fully local** (default) and log from the home-screen app, filling gaps in the
  day view.
- **Relay a wake-up ping through ntfy.sh.** Uncomment `NTFY_UPSTREAM_BASE_URL` in
  `docker-compose.yml`. Your server then sends only a message ID and a hash of the topic to
  ntfy.sh, which wakes the phone; the phone fetches the actual reminder and buttons from
  your homelab. The reminder text and your data never leave your network, but the homelab
  needs outgoing internet access.

## Configuration

Set these in `.env`. The compose file turns them into the app's own settings.

| Variable | Default | Meaning |
|---|---|---|
| `HOMELAB_HOST` | required | Address your phone uses for the homelab |
| `APP_PORT` | `8000` | Port of the tracker |
| `NTFY_PORT` | `8080` | Port of ntfy |
| `TZ` | `Europe/Belgrade` | Your time zone |
| `NTFY_TOPIC` | `fifteen-minutes` | Topic the reminders are published to |
| `NTFY_TOKEN` | empty | Access token, only if you turn on auth in ntfy |
| `REMINDERS_ENABLED` | `true` | `false` stops the 15-minute reminders |

Your sleep window, categories, goals and dashboard layout are set in the app under
**Settings**.

## How time is counted

- A day is split into 15-minute slots (96 a day; 92 or 100 on daylight-saving change days).
- Slots inside your sleep window are ignored everywhere. A bedtime before noon (e.g. 01:00)
  belongs to the night that started the evening before.
- Each category has a score from −2 to +2. The **productivity score** is the average score
  of your logged slots, shown from 0 (all −2) to 100 (all +2); 50 is neutral.
- **Coverage** is the share of your awake time, up to now, that you logged.

## Backups

The CSV export (**Settings → Export**) is a readable copy of everything you logged. For a
full backup of the database, including categories, goals and settings:

```bash
docker compose exec app python -c "import sqlite3; sqlite3.connect('/data/fifteen.db').backup(sqlite3.connect('/data/backup.db'))"
docker compose cp app:/data/backup.db ./fifteen-backup.db
```

To restore a backup into the running app, then restart it:

```bash
docker compose cp ./fifteen-backup.db app:/data/restore.db
docker compose exec app python -c "import sqlite3; sqlite3.connect('/data/restore.db').backup(sqlite3.connect('/data/fifteen.db'))"
docker compose restart app
```

## Updating

```bash
git pull
docker compose up -d --build
```

Database migrations run automatically when the app starts.

## Development

Needs [uv](https://docs.astral.sh/uv/).

```bash
uv sync
uv run pytest
uv run ruff check . && uv run ruff format --check .
```

Run the app locally, reachable from your phone on the same Wi-Fi:

```bash
REMINDERS_ENABLED=false uv run uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```

Without `REMINDERS_ENABLED=false` it sends reminders to `NTFY_URL`
(default `http://localhost:8080`). Data goes to `./data/fifteen.db`.

Run only one worker (`--workers 1`, the default): the reminder job runs inside the web
process, and more workers would send every reminder more than once.

Project layout:

```
app/
  main.py         app factory, startup (migrations, seed data, scheduler)
  slots.py        15-minute slot, day, sleep and snooze maths (pure functions)
  services.py     logging, ranges, sleep settings, snooze
  reminders.py    decides whether a reminder is due and builds it
  scheduler.py    the 15-minute reminder job
  notify.py       ntfy client
  stats.py        dashboard numbers;  charts.py  chart geometry
  catalog.py      categories, goals, CSV export
  routes/         pages and endpoints
  templates/, static/
migrations/       Alembic
tests/
```
