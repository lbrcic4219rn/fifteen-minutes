from datetime import datetime, time

import pytest
from sqlalchemy import select

from app.models import Category, Entry, SleepOverride, Snooze
from app.services import (
    ValidationError,
    build_day,
    clear_range,
    fill_range,
    log_slot,
    pending_slots,
    previous_entry,
)
from tests.conftest import NOW, TZ


def at(hh, mm=0, day=17):
    return datetime(2026, 12, day, hh, mm, tzinfo=TZ)


def cat(session, name):
    return session.scalars(select(Category).where(Category.name == name)).one()


def test_log_slot_upserts(seeded):
    work, rest = cat(seeded, "Deep work"), cat(seeded, "Rest")
    log_slot(seeded, at(10), work.id, " first ", "manual", NOW)
    log_slot(seeded, at(10), rest.id, "second", "notification", NOW)
    entries = seeded.scalars(select(Entry)).all()
    assert len(entries) == 1
    assert (entries[0].category_id, entries[0].note, entries[0].source) == (
        rest.id,
        "second",
        "notification",
    )


def test_log_slot_strips_note(seeded):
    e = log_slot(seeded, at(10), cat(seeded, "Rest").id, "  hi  ", "manual", NOW)
    assert e.note == "hi"


def test_current_slot_can_be_logged_but_not_future(seeded):
    rest = cat(seeded, "Rest").id
    log_slot(seeded, at(14), rest, "", "manual", NOW)  # 14:00 is in progress at 14:07
    with pytest.raises(ValidationError):
        log_slot(seeded, at(14, 15), rest, "", "manual", NOW)


def test_log_slot_rejects_unaligned_and_archived(seeded):
    rest = cat(seeded, "Rest")
    with pytest.raises(ValidationError):
        log_slot(seeded, at(10, 5), rest.id, "", "manual", NOW)
    rest.archived = True
    seeded.commit()
    with pytest.raises(ValidationError):
        log_slot(seeded, at(10), rest.id, "", "manual", NOW)


def test_previous_entry(seeded):
    work = cat(seeded, "Deep work").id
    log_slot(seeded, at(9), work, "", "manual", NOW)
    log_slot(seeded, at(9, 30), cat(seeded, "Eating").id, "", "manual", NOW)
    assert previous_entry(seeded, at(10)).slot_start == at(9, 30)
    assert previous_entry(seeded, at(9, 30)).slot_start == at(9)
    assert previous_entry(seeded, at(9)) is None


def test_fill_range_inclusive_either_order_and_replaces(seeded):
    work, meet = cat(seeded, "Deep work").id, cat(seeded, "Meeting").id
    log_slot(seeded, at(10, 15), work, "old", "manual", NOW)
    n = fill_range(seeded, at(11), at(10), meet, "standup", TZ, NOW)
    assert n == 5  # 10:00, 10:15, 10:30, 10:45, 11:00
    entries = seeded.scalars(select(Entry).order_by(Entry.slot_start)).all()
    assert [e.slot_start for e in entries] == [at(10), at(10, 15), at(10, 30), at(10, 45), at(11)]
    assert all(e.category_id == meet and e.note == "standup" for e in entries)
    assert all(e.source == "range" for e in entries)


def test_fill_range_skips_sleep_and_future(seeded):
    rest = cat(seeded, "Rest").id
    # 06:00-08:00: sleep until 07:00 by default.
    assert fill_range(seeded, at(6), at(7, 45), rest, "", TZ, NOW) == 4
    # 13:30-15:00 at 14:07: only 13:30, 13:45, 14:00 have started.
    assert fill_range(seeded, at(13, 30), at(15), rest, "", TZ, NOW) == 3


def test_clear_range(seeded):
    rest = cat(seeded, "Rest").id
    fill_range(seeded, at(9), at(10), rest, "", TZ, NOW)
    assert clear_range(seeded, at(9, 15), at(9, 45)) == 3
    assert [e.slot_start for e in seeded.scalars(select(Entry))] == [at(9), at(10)]


def test_pending_slots_skips_logged_asleep_and_snoozed(seeded):
    rest = cat(seeded, "Rest").id
    fill_range(seeded, at(7), at(11, 45), rest, "", TZ, NOW)
    seeded.add(Snooze(start=at(12), end=at(13)))
    seeded.commit()
    pending = pending_slots(seeded, NOW, TZ)
    # Last 24h: yesterday 14:00-23:00 is awake and unlogged (36 slots), then
    # today 13:00, 13:15, 13:30, 13:45. 14:00 has not ended yet.
    assert pending[0] == at(14, day=16)
    assert pending[-4:] == [at(13), at(13, 15), at(13, 30), at(13, 45)]
    assert len(pending) == 36 + 4


def test_pending_respects_sleep_override(seeded):
    seeded.add(
        SleepOverride(date=datetime(2026, 12, 16).date(), sleep_start=time(1), wake_time=time(9))
    )
    seeded.commit()
    pending = pending_slots(seeded, NOW, TZ)
    assert at(23, 45, day=16) in pending
    assert at(0, 45) in pending
    assert at(1) not in pending
    assert at(9) in pending


def test_build_day(seeded):
    rest = cat(seeded, "Rest").id
    fill_range(seeded, at(7), at(8, 45), rest, "", TZ, NOW)
    view = build_day(seeded, NOW.date(), TZ, NOW)
    assert view.awake == 64
    assert view.logged == 8
    assert view.hours[0][0] == "07"
    assert all(len(row) == 4 for _, row in view.hours)
    future = [s for _, row in view.hours for s in row if s.future]
    assert future[0].start == at(14, 15)
