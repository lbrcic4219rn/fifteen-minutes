"""Decides whether a reminder is due and builds it."""

from datetime import datetime
from zoneinfo import ZoneInfo

from sqlalchemy.orm import Session

from app.models import Entry
from app.notify import HttpAction, Message
from app.services import (
    load_sleep_config,
    pending_slots,
    previous_entry,
    snoozes_between,
    top_categories,
)
from app.slots import SLOT, is_snoozed, previous_slot
from app.web import slot_key


def _hm(dt: datetime, tz: ZoneInfo) -> str:
    return dt.astimezone(tz).strftime("%H:%M")


def build_reminder(session: Session, now: datetime, tz: ZoneInfo, base_url: str) -> Message | None:
    """The reminder for the slot that just ended at `now`, or None if none is due
    (asleep, snoozed or already logged)."""
    slot = previous_slot(now)
    if load_sleep_config(session).asleep(slot, tz):
        return None
    if is_snoozed(slot, snoozes_between(session, slot, slot + SLOT)):
        return None
    if session.get(Entry, slot) is not None:
        return None

    key = slot_key(slot)
    api = f"{base_url}/api/log"
    actions: list[HttpAction] = []
    prev = previous_entry(session, slot)
    if prev is not None:
        cat = prev.category
        actions.append(HttpAction(f"↻ {cat.name}", api, {"slot": key, "category_id": cat.id}))
    exclude = {prev.category_id} if prev else set()
    for cat in top_categories(session, now, 3 - len(actions), exclude=exclude):
        actions.append(
            HttpAction(f"{cat.icon} {cat.name}".strip(), api, {"slot": key, "category_id": cat.id})
        )

    others = len(pending_slots(session, now, tz)) - 1
    message = f"What did you do {_hm(slot, tz)}–{_hm(slot + SLOT, tz)}?"
    if others > 0:
        message += f" ({others} more unlogged)"
    return Message(
        title="fifteen-minutes",
        message=message,
        click=f"{base_url}/log?slot={key}",
        tags=["stopwatch"],
        actions=actions,
    )
