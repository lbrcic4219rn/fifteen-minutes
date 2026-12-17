"""Logging operations on top of the DB. Routes stay thin; this is what tests exercise."""

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.models import Category, Entry, Setting, SleepOverride, Snooze
from app.slots import (
    SLOT,
    SleepWindow,
    day_slots,
    floor_slot,
    is_asleep,
    is_snoozed,
    iter_slots,
)


class ValidationError(ValueError):
    """User input that cannot be applied; routes turn it into a 400."""


@dataclass(frozen=True)
class SleepConfig:
    default: SleepWindow
    overrides: dict[date, SleepWindow]

    def asleep(self, slot: datetime, tz: ZoneInfo) -> bool:
        return is_asleep(slot, self.default, self.overrides, tz)


def load_sleep_config(session: Session) -> SleepConfig:
    setting = session.get(Setting, "sleep_window")
    default = SleepWindow.from_setting(setting.value) if setting else SleepWindow(time(23), time(7))
    overrides = {
        o.date: SleepWindow(o.sleep_start, o.wake_time)
        for o in session.scalars(select(SleepOverride))
    }
    return SleepConfig(default, overrides)


def active_categories(session: Session) -> list[Category]:
    return list(
        session.scalars(
            select(Category)
            .where(Category.archived.is_(False))
            .order_by(Category.sort_order, Category.id)
        )
    )


def require_category(session: Session, category_id: int) -> Category:
    cat = session.get(Category, category_id)
    if cat is None or cat.archived:
        raise ValidationError("Unknown category")
    return cat


def entries_between(session: Session, start: datetime, end: datetime) -> dict[datetime, Entry]:
    rows = session.scalars(select(Entry).where(Entry.slot_start >= start, Entry.slot_start < end))
    return {e.slot_start: e for e in rows}


def snoozes_between(
    session: Session, start: datetime, end: datetime
) -> list[tuple[datetime, datetime]]:
    rows = session.execute(
        select(Snooze.start, Snooze.end).where(Snooze.start < end, Snooze.end > start)
    )
    return [(s, e) for s, e in rows]


def previous_entry(
    session: Session, slot: datetime, within: timedelta = timedelta(hours=24)
) -> Entry | None:
    """The latest logged slot before `slot` (what "Same as before" repeats)."""
    return session.scalars(
        select(Entry)
        .where(Entry.slot_start < slot, Entry.slot_start >= slot - within)
        .order_by(Entry.slot_start.desc())
        .limit(1)
    ).first()


def _check_not_future(slot: datetime, now: datetime) -> None:
    if slot > floor_slot(now):
        raise ValidationError("Can't log a slot that hasn't started yet")


def upsert_entry(
    session: Session,
    slot: datetime,
    category_id: int,
    note: str,
    source: str,
) -> Entry:
    entry = session.get(Entry, slot)
    if entry is None:
        entry = Entry(slot_start=slot)
        session.add(entry)
    entry.category_id = category_id
    entry.note = note.strip()[:500]
    entry.source = source
    return entry


def log_slot(
    session: Session,
    slot: datetime,
    category_id: int,
    note: str,
    source: str,
    now: datetime,
) -> Entry:
    if floor_slot(slot) != slot:
        raise ValidationError("Slot must start on a 15-minute boundary")
    _check_not_future(slot, now)
    require_category(session, category_id)
    entry = upsert_entry(session, slot, category_id, note, source)
    session.commit()
    return entry


def range_slots(
    first: datetime, last: datetime, sleep: SleepConfig, tz: ZoneInfo, now: datetime
) -> list[datetime]:
    """Awake, already-started slots from `first` to `last` inclusive (either order)."""
    first, last = sorted((floor_slot(first), floor_slot(last)))
    if last - first > timedelta(days=2):
        raise ValidationError("Range is too long")
    current = floor_slot(now)
    return [s for s in iter_slots(first, last + SLOT) if s <= current and not sleep.asleep(s, tz)]


def fill_range(
    session: Session,
    first: datetime,
    last: datetime,
    category_id: int,
    note: str,
    tz: ZoneInfo,
    now: datetime,
    source: str = "range",
) -> int:
    """Log every awake slot in the range with one category. Replaces existing entries."""
    require_category(session, category_id)
    slots = range_slots(first, last, load_sleep_config(session), tz, now)
    for s in slots:
        upsert_entry(session, s, category_id, note, source)
    session.commit()
    return len(slots)


def clear_range(session: Session, first: datetime, last: datetime) -> int:
    first, last = sorted((floor_slot(first), floor_slot(last)))
    result = session.execute(
        delete(Entry).where(Entry.slot_start >= first, Entry.slot_start <= last)
    )
    session.commit()
    return result.rowcount


def pending_slots(
    session: Session, now: datetime, tz: ZoneInfo, lookback: timedelta = timedelta(hours=24)
) -> list[datetime]:
    """Ended, awake, unsnoozed slots of the last `lookback` that have no entry, oldest first."""
    end = floor_slot(now)  # slots starting before this have fully ended
    start = end - lookback
    sleep = load_sleep_config(session)
    logged = entries_between(session, start, end)
    snoozes = snoozes_between(session, start, end)
    return [
        s
        for s in iter_slots(start, end)
        if s not in logged and not sleep.asleep(s, tz) and not is_snoozed(s, snoozes)
    ]


@dataclass(frozen=True)
class DaySlot:
    start: datetime
    entry: Entry | None
    future: bool
    snoozed: bool


@dataclass(frozen=True)
class DayView:
    day: date
    hours: list[tuple[str, list[DaySlot]]]  # ("09", [4 slots]) in local time
    awake: int
    logged: int


def build_day(session: Session, day: date, tz: ZoneInfo, now: datetime) -> DayView:
    all_slots = day_slots(day, tz)
    start, end = all_slots[0], all_slots[-1] + SLOT
    sleep = load_sleep_config(session)
    entries = entries_between(session, start, end)
    snoozes = snoozes_between(session, start, end)
    current = floor_slot(now)

    hours: list[tuple[str, list[DaySlot]]] = []
    for s in all_slots:
        if sleep.asleep(s, tz):
            continue
        item = DaySlot(s, entries.get(s), s > current, is_snoozed(s, snoozes))
        label = s.astimezone(tz).strftime("%H")
        # Group consecutive slots by local hour; a repeated DST hour forms its own row.
        if hours and hours[-1][0] == label and len(hours[-1][1]) < 4:
            hours[-1][1].append(item)
        else:
            hours.append((label, [item]))

    awake_slots = [s for _, row in hours for s in row]
    return DayView(
        day=day,
        hours=hours,
        awake=len(awake_slots),
        logged=sum(1 for s in awake_slots if s.entry is not None),
    )
