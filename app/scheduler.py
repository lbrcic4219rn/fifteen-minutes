"""Background job that sends a reminder at every slot boundary (:00, :15, :30, :45).

Runs inside the web process, so run uvicorn with a single worker.
"""

import logging
from datetime import UTC, datetime

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import get_engine
from app.notify import publish
from app.reminders import build_reminder
from app.services import apply_snooze_prefills

log = logging.getLogger(__name__)


def reminder_tick(now: datetime | None = None) -> bool:
    """Send the reminder for the slot that just ended, if one is due. Returns True if sent."""
    settings = get_settings()
    now = now or datetime.now(UTC)
    with Session(get_engine(), expire_on_commit=False) as session:
        apply_snooze_prefills(session, now, settings.zone)
        msg = build_reminder(session, now, settings.zone, settings.base_url)
    if msg is None:
        return False
    try:
        publish(msg, settings)
    except Exception:
        log.exception("Failed to send reminder to ntfy")
        return False
    log.info("Reminder sent: %s", msg.message)
    return True


def start_scheduler() -> BackgroundScheduler:
    scheduler = BackgroundScheduler(timezone=get_settings().zone)
    scheduler.add_job(
        reminder_tick,
        # A few seconds past the boundary so the slot has fully ended.
        CronTrigger(minute="0,15,30,45", second=5),
        id="reminder",
        coalesce=True,
        max_instances=1,
        misfire_grace_time=120,  # a reminder more than 2 minutes late is skipped
    )
    scheduler.start()
    return scheduler
