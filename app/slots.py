"""Pure time-slot logic: 15-minute slots, local days, sleep windows and snoozes.

Conventions
-----------
* A slot is identified by its start time, a timezone-aware UTC datetime aligned to
  15 minutes. Slots are half-open intervals [start, start + 15m).
* Flooring in UTC equals flooring in local time for every real-world offset (they are
  all multiples of 15 minutes), so DST never breaks slot alignment.
* A local day runs from local midnight to the next local midnight, so it has 96 slots
  normally, 92 on spring-forward days and 100 on fall-back days.
* The "night of date D" is the sleep that starts on the evening of D. If the bedtime is
  before noon (e.g. 01:00), it belongs to the evening of D and falls on D+1.
* A slot is asleep when its start is inside [bedtime, wake time).
"""

from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

SLOT = timedelta(minutes=15)
NOON = time(12, 0)


@dataclass(frozen=True)
class SleepWindow:
    sleep_start: time
    wake_time: time

    @classmethod
    def from_setting(cls, value: Mapping[str, str]) -> "SleepWindow":
        return cls(time.fromisoformat(value["sleep_start"]), time.fromisoformat(value["wake_time"]))


def _require_aware(dt: datetime) -> None:
    if dt.tzinfo is None:
        raise ValueError("naive datetime; pass a timezone-aware datetime")


def floor_slot(dt: datetime) -> datetime:
    """Start of the slot containing `dt`, in UTC."""
    _require_aware(dt)
    utc = dt.astimezone(UTC)
    return utc.replace(minute=utc.minute - utc.minute % 15, second=0, microsecond=0)


def ceil_slot(dt: datetime) -> datetime:
    """The first slot boundary at or after `dt`, in UTC."""
    floor = floor_slot(dt)
    return floor if floor == dt.astimezone(UTC) else floor + SLOT


def slot_end(slot: datetime) -> datetime:
    return slot + SLOT


def previous_slot(now: datetime) -> datetime:
    """The most recent slot that has fully ended at `now` (what a reminder asks about)."""
    return floor_slot(now) - SLOT


def local_to_utc(d: date, t: time, tz: ZoneInfo) -> datetime:
    """Local wall-clock time to UTC. Ambiguous times use the first occurrence; times in a
    DST gap are shifted forward by the gap (zoneinfo fold=0 behaviour)."""
    return datetime.combine(d, t, tzinfo=tz).astimezone(UTC)


def local_date(slot: datetime, tz: ZoneInfo) -> date:
    _require_aware(slot)
    return slot.astimezone(tz).date()


def iter_slots(start: datetime, end: datetime) -> Iterator[datetime]:
    """Slots whose start is in [start, end). `start` is floored to a slot boundary."""
    _require_aware(end)
    cur = floor_slot(start)
    end = end.astimezone(UTC)
    while cur < end:
        yield cur
        cur += SLOT


def day_bounds(d: date, tz: ZoneInfo) -> tuple[datetime, datetime]:
    return local_to_utc(d, time(0), tz), local_to_utc(d + timedelta(days=1), time(0), tz)


def day_slots(d: date, tz: ZoneInfo) -> list[datetime]:
    return list(iter_slots(*day_bounds(d, tz)))


def night_interval(night: date, window: SleepWindow, tz: ZoneInfo) -> tuple[datetime, datetime]:
    """UTC [start, end) of the sleep belonging to the evening of `night`.

    Equal bedtime and wake time means no sleep (an empty interval).
    """
    start_day = night if window.sleep_start >= NOON else night + timedelta(days=1)
    start = local_to_utc(start_day, window.sleep_start, tz)
    if window.sleep_start == window.wake_time:
        return start, start
    wake_day = start_day if window.wake_time > window.sleep_start else start_day + timedelta(days=1)
    return start, local_to_utc(wake_day, window.wake_time, tz)


def is_asleep(
    slot: datetime,
    default: SleepWindow,
    overrides: Mapping[date, SleepWindow],
    tz: ZoneInfo,
) -> bool:
    d = local_date(slot, tz)
    # Only the night starting the evening before and the one starting this evening can
    # contain a slot on date d (assuming nobody sleeps more than ~24h).
    for night in (d - timedelta(days=1), d):
        start, end = night_interval(night, overrides.get(night, default), tz)
        if start <= slot < end:
            return True
    return False


def awake_slots(
    d: date,
    default: SleepWindow,
    overrides: Mapping[date, SleepWindow],
    tz: ZoneInfo,
) -> list[datetime]:
    return [s for s in day_slots(d, tz) if not is_asleep(s, default, overrides, tz)]


def is_snoozed(slot: datetime, snoozes: Iterable[tuple[datetime, datetime]]) -> bool:
    """True if the slot's start is inside any [start, end) snooze interval."""
    return any(start <= slot < end for start, end in snoozes)
