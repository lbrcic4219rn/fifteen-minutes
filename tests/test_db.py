from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError, StatementError

from app.models import Category, Entry, Setting, SleepOverride, Snooze
from app.seed import DEFAULT_CATEGORIES, seed_defaults


def test_seed_is_idempotent(session):
    seed_defaults(session)
    seed_defaults(session)
    assert session.scalar(select(func.count()).select_from(Category)) == len(DEFAULT_CATEGORIES)
    assert session.get(Setting, "sleep_window").value == {
        "sleep_start": "23:00",
        "wake_time": "07:00",
    }


def test_seed_keeps_user_changes(session):
    seed_defaults(session)
    session.get(Setting, "sleep_window").value = {"sleep_start": "00:00", "wake_time": "08:00"}
    session.commit()
    seed_defaults(session)
    assert session.get(Setting, "sleep_window").value["sleep_start"] == "00:00"


def test_entry_datetime_roundtrips_as_aware_utc(session):
    seed_defaults(session)
    cat = session.scalars(select(Category)).first()
    slot = datetime(2026, 12, 17, 10, 0, tzinfo=ZoneInfo("Europe/Belgrade"))
    session.add(Entry(slot_start=slot, category_id=cat.id))
    session.commit()
    session.expunge_all()
    got = session.scalars(select(Entry)).one()
    assert got.slot_start == slot
    assert got.slot_start.tzinfo is UTC
    assert got.category.name == cat.name


def test_naive_datetime_is_rejected(session):
    seed_defaults(session)
    cat = session.scalars(select(Category)).first()
    session.add(Entry(slot_start=datetime(2026, 12, 17, 10), category_id=cat.id))
    with pytest.raises(StatementError):
        session.commit()


def test_score_out_of_range_is_rejected(session):
    session.add(Category(name="Bad", color="#000000", score=3))
    with pytest.raises(IntegrityError):
        session.commit()


def test_category_with_entries_cannot_be_deleted(session):
    seed_defaults(session)
    cat = session.scalars(select(Category)).first()
    session.add(Entry(slot_start=datetime(2026, 12, 17, 9, tzinfo=UTC), category_id=cat.id))
    session.commit()
    session.delete(cat)
    with pytest.raises(IntegrityError):
        session.commit()


def test_snooze_end_must_be_after_start(session):
    now = datetime(2026, 12, 17, 9, tzinfo=UTC)
    session.add(Snooze(start=now, end=now - timedelta(minutes=15)))
    with pytest.raises(IntegrityError):
        session.commit()


def test_sleep_override_roundtrip(session):
    session.add(SleepOverride(date=date(2026, 12, 17), sleep_start=time(1, 30), wake_time=time(9)))
    session.commit()
    session.expunge_all()
    got = session.get(SleepOverride, date(2026, 12, 17))
    assert (got.sleep_start, got.wake_time) == (time(1, 30), time(9))
