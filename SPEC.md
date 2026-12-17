# fifteen-minutes — Spec

Self-hosted tracker for what you do in every 15-minute slot of your waking day, with
productivity analytics. Runs on the homelab, reachable over LAN and Tailscale/WireGuard.

## Decisions

| Area | Choice |
|---|---|
| Backend | Python 3.12, FastAPI, SQLAlchemy 2.0, Alembic, APScheduler |
| Frontend | Server-rendered Jinja2 with plain forms, charts drawn by the app (HTML/SVG, no chart library or CDN), mobile-first CSS |
| Database | SQLite (single file on a Docker volume) |
| Reminders | Self-hosted ntfy, bundled in docker-compose |
| Classification | User-defined categories, each with a score from -2 to +2 |
| Sleep | Default sleep window plus per-day overrides; no reminders while asleep |
| Snooze | Quick snooze (30m / 1h / 2h / until a time) with an optional pre-fill category |
| Auth | None (single user, trusted LAN/VPN) |
| Deploy | Docker Compose, x86_64 |
| Timezone | `Europe/Belgrade` (set with the `TZ` env var) |
| Export | CSV |
| Tooling | `uv`, `ruff`, `pytest` |

## Core concepts

- **Slot**: a 15-minute interval identified by its start time (stored in UTC, shown in
  local time). On DST days the day has 92 or 100 slots, which the app handles correctly.
- **Awake window**: slots outside the sleep window. Only these slots get reminders and
  count as "trackable" in the stats.
- **Coverage**: the share of awake slots that are logged. Shown so the stats stay honest
  when data is missing.

## Data model

```
categories   id, name, icon, score (-2..+2), sort_order, archived
entries      slot_start (PK, UTC), category_id, note, source (manual|notification|range|snooze), updated_at
snoozes      id, start, end, category_id (nullable), created_at
sleep_overrides  date (PK), sleep_start, wake_time      -- overrides the default for that night
goals        id, category_id, period (day|week|month), comparator (gte|lte), hours, active
settings     key, value (JSON)   -- default sleep window, dashboard widget toggles, ntfy topic…
```

Seeded categories (all editable): Deep work +2, Learning +2, Exercise +1, Chores +1,
Admin/errands +1, Meeting 0, Commute 0, Eating 0, Social 0, Rest 0,
Entertainment −1, Social media −2.

## Logging

1. **Reminder**: at each slot boundary (10:15) the scheduler checks whether the slot that
   just ended (10:00–10:15) is awake, not snoozed and not yet logged. If all three are true,
   it sends an ntfy notification: *"What did you do 10:00–10:15?"*
2. **Notification actions** (ntfy allows at most 3): `[Same: <previous category>]`,
   then your 2 most-used categories from the last 14 days. Each button is an HTTP POST to
   the app, so you log without opening anything. Tapping the notification body opens
   `/log?slot=…`.
3. **Log page**: a big category grid (one tap), a "Same as before" button and an optional
   note field. It shows the oldest unlogged slots of today first.
4. **Fill a range**: the day view shows 15-minute blocks (logged ones colored by their category's score,
   empty ones gray). Tap the start block and the end block, pick a category, and the
   whole range is filled.
5. **Edit**: tap any logged block to change it.

## Snooze

- Quick buttons on the home page and log page: **30m, 1h, 2h, Until…** (time picker).
- Optional category: if you set one, the covered slots are pre-filled as each one ends
  (`source=snooze`, editable later). Without one, the slots are left empty for backfill.
- An active snooze shows as a banner with an **End now** button.

## Sleep

- The default window comes from settings (e.g. 23:00 → 07:00, crossing midnight).
- "Tonight / this morning" override on the home page: you set a different bedtime or
  wake time for one specific date.
- Sleep slots are not shown as gaps and are left out of all stats.

## Dashboard

Range selector (today / 7d / 30d / 90d / custom). Each widget has a toggle in
Settings → Dashboard, and the toggles are saved.

1. **Daily score + trend**: a line chart of the daily score, with a 7-day rolling average.
   *Daily score* = average category score over logged slots, mapped from −2..+2 to 0–100.
   *Productive hours* (slots with score > 0) are shown beside it.
2. **Time per category**: sorted horizontal bars for the range, plus each day stacked by
   productivity level (−2 … +2).
3. **Day heatmap**: rows = days, columns = awake 15-minute slots, colored by score. Not by
   category: 12+ category colors can't be told apart reliably. Shows *when* you are productive.
4. **Goals**: progress bars, e.g. "Deep work ≥ 20h / week", "Social media ≤ 5h / week",
   colored by on-track or off-track status.
5. **Coverage**: logged ÷ awake slots for the range.

## Settings pages

Categories (CRUD, score, reorder, archive; the color follows the score: red bad, gray neutral, green good), sleep window, goals, dashboard
toggles, ntfy phone-setup details + test button, CSV export (`/settings/export.csv?start=&end=`).

## Deployment

```
docker-compose.yml
  app    build: .            port ${APP_PORT:-8000}   volume app-data:/data           env from .env (HOMELAB_HOST required)
  ntfy   binwiederhier/ntfy  port ${NTFY_PORT:-8080}  volume ntfy-cache:/var/cache/ntfy (base-url = http://HOMELAB_HOST:NTFY_PORT)
```

- `HOMELAB_HOST` must be the Tailscale MagicDNS / LAN hostname (it builds `PUBLIC_URL`) so that notification buttons
  work from the phone at home and away.
- Phone setup: install the ntfy app → add server `http://<homelab>:8080` → subscribe to the topic.
- APScheduler runs inside the app process (single worker), firing at :00/:15/:30/:45.

## Project layout

```
app/
  main.py            FastAPI app, routes mounted
  config.py          pydantic-settings (env)
  db.py, models.py   SQLAlchemy
  slots.py           slot math, sleep/snooze/awake logic (pure, well-tested)
  scheduler.py       reminder job + snooze pre-fill
  notify.py          ntfy client
  stats.py           aggregations for dashboard
  routes/            log.py, day.py, dashboard.py, settings.py, api.py
  templates/, static/
migrations/          Alembic
tests/
Dockerfile, docker-compose.yml, pyproject.toml
```

## Milestones

1. Skeleton: models, migrations, seed categories, slot logic + tests.
2. Logging: log page, day view with range fill, edit, notes.
3. Reminders: scheduler + ntfy with action buttons, sleep window and overrides.
4. Snooze with pre-fill.
5. Dashboard: 4 widgets, toggles, range selector.
6. Settings pages, goals, CSV export.
7. Docker Compose, README with phone setup.

All seven are done.

## Open question

iPhone reminders while the ntfy app is closed. iOS only wakes closed apps through Apple's
push service, so a fully local ntfy can't do it. Options: keep it local (reminders only with
the ntfy app open), relay a wake-up ping through ntfy.sh (`NTFY_UPSTREAM_BASE_URL`, no
message content leaves the network), or a fully local calendar feed (.ics of awake slots
with alerts that fire on the phone itself) or iOS Shortcuts automations.

## Out of scope (for now)

Multiple users, login, a native app, LLM auto-classification, JSON import/backups.
