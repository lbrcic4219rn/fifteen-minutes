"""Logging operations on top of the DB. Routes stay thin; this is what tests exercise."""

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.models import Category, Entry, Setting, SleepOverride, Snooze
from app.slots import (
    SLOT,
    SleepWindow,
    ceil_slot,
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


# --- sleep settings -------------------------------------------------------


def current_night(now: datetime, tz: ZoneInfo) -> date:
    """The night you are heading into (or in). Before noon it is still last night."""
    local = now.astimezone(tz)
    return local.date() if local.time() >= time(12) else local.date() - timedelta(days=1)


def set_default_sleep(session: Session, window: SleepWindow) -> None:
    value = {
        "sleep_start": window.sleep_start.strftime("%H:%M"),
        "wake_time": window.wake_time.strftime("%H:%M"),
    }
    setting = session.get(Setting, "sleep_window")
    if setting is None:
        session.add(Setting(key="sleep_window", value=value))
    else:
        setting.value = value
    session.commit()


def set_sleep_override(session: Session, night: date, window: SleepWindow) -> None:
    override = session.get(SleepOverride, night) or SleepOverride(date=night)
    override.sleep_start = window.sleep_start
    override.wake_time = window.wake_time
    session.merge(override)
    session.commit()


def delete_sleep_override(session: Session, night: date) -> None:
    session.execute(delete(SleepOverride).where(SleepOverride.date == night))
    session.commit()


def sleep_overrides_from(session: Session, start: date) -> list[SleepOverride]:
    return list(
        session.scalars(
            select(SleepOverride).where(SleepOverride.date >= start).order_by(SleepOverride.date)
        )
    )


# --- notification helpers -------------------------------------------------


def top_categories(
    session: Session,
    now: datetime,
    n: int,
    exclude: set[int] | None = None,
    days: int = 14,
) -> list[Category]:
    """The `n` most-logged active categories of the last `days`, topped up with the
    first categories in sort order when there is not enough history."""
    exclude = set(exclude or ())
    counts = session.execute(
        select(Entry.category_id, func.count().label("n"))
        .where(Entry.slot_start >= now - timedelta(days=days), Entry.slot_start < now)
        .group_by(Entry.category_id)
        .order_by(func.count().desc(), Entry.category_id)
    ).all()
    active = {c.id: c for c in active_categories(session)}
    picked: list[Category] = []
    for cat_id, _ in counts:
        if cat_id in active and cat_id not in exclude and len(picked) < n:
            picked.append(active[cat_id])
            exclude.add(cat_id)
    for cat in active.values():
        if len(picked) >= n:
            break
        if cat.id not in exclude:
            picked.append(cat)
            exclude.add(cat.id)
    return picked


# --- snooze ---------------------------------------------------------------

MAX_SNOOZE = timedelta(hours=24)


def active_snooze(session: Session, now: datetime) -> Snooze | None:
    """The snooze covering `now`, if any."""
    return session.scalars(
        select(Snooze)
        .where(Snooze.start <= now, Snooze.end > now)
        .order_by(Snooze.end.desc())
        .limit(1)
    ).first()


def snooze_end_for_until(until: time, now: datetime, tz: ZoneInfo) -> datetime:
    """The next local occurrence of `until` after `now` (today, or tomorrow if already past)."""
    local_now = now.astimezone(tz)
    end = datetime.combine(local_now.date(), until, tzinfo=tz)
    if end <= local_now:
        end = datetime.combine(local_now.date() + timedelta(days=1), until, tzinfo=tz)
    return end


def create_snooze(
    session: Session,
    now: datetime,
    end: datetime,
    tz: ZoneInfo,
    category_id: int | None = None,
) -> Snooze:
    """Snooze reminders from the current slot until `end` (rounded up to a slot boundary).

    The slot in progress is included, so its reminder is skipped too. A snooze that is
    already active is replaced by the new one.
    """
    if category_id is not None:
        require_category(session, category_id)
    start = floor_slot(now)
    end = ceil_slot(end)
    if end <= now:
        raise ValidationError("Snooze must end in the future")
    if end - now > MAX_SNOOZE:
        raise ValidationError("Snooze can be at most 24 hours")
    current = active_snooze(session, now)
    if current is not None:
        _stop_snooze(session, current, now, tz)
    snooze = Snooze(start=start, end=end, category_id=category_id)
    session.add(snooze)
    session.commit()
    return snooze


def _stop_snooze(session: Session, snooze: Snooze, now: datetime, tz: ZoneInfo) -> None:
    # Pre-fill what has already ended first, so ending early never loses those slots.
    if snooze.category_id is not None:
        _prefill(session, snooze, now, tz)
    # The slot in progress is no longer snoozed, so you get asked about it.
    new_end = floor_slot(now)
    if new_end <= snooze.start:
        session.delete(snooze)
    else:
        snooze.end = new_end


def end_snooze(session: Session, now: datetime, tz: ZoneInfo) -> bool:
    snooze = active_snooze(session, now)
    if snooze is None:
        return False
    _stop_snooze(session, snooze, now, tz)
    session.commit()
    return True


def _prefill(session: Session, snooze: Snooze, now: datetime, tz: ZoneInfo) -> int:
    """Log the ended, awake, unlogged slots of a snooze with its category."""
    sleep = load_sleep_config(session)
    until = min(snooze.end, floor_slot(now))  # only slots that have fully ended
    if until <= snooze.start:
        return 0
    logged = entries_between(session, snooze.start, until)
    filled = 0
    for s in iter_slots(snooze.start, until):
        if s not in logged and not sleep.asleep(s, tz):
            upsert_entry(session, s, snooze.category_id, "", "snooze")
            filled += 1
    return filled


def apply_snooze_prefills(
    session: Session, now: datetime, tz: ZoneInfo, lookback: timedelta = timedelta(days=2)
) -> int:
    """Fill ended slots of recent snoozes that have a category. Idempotent; never
    overwrites an entry you logged yourself."""
    snoozes = session.scalars(
        select(Snooze).where(
            Snooze.category_id.is_not(None),
            Snooze.end > now - lookback,
            Snooze.start < now,
        )
    ).all()
    filled = sum(_prefill(session, s, now, tz) for s in snoozes)
    if filled:
        session.commit()
    return filled
