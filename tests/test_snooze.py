from datetime import datetime, time, timedelta

import pytest
from sqlalchemy import select

from app.models import Category, Entry, Snooze
from app.reminders import build_reminder
from app.services import (
    ValidationError,
    active_snooze,
    apply_snooze_prefills,
    create_snooze,
    end_snooze,
    log_slot,
    snooze_end_for_until,
)
from app.slots import ceil_slot
from tests.conftest import TZ


def at(hh, mm=0, day=17):
    return datetime(2026, 12, day, hh, mm, tzinfo=TZ)


def cat_id(session, name):
    return session.scalars(select(Category.id).where(Category.name == name)).one()


def entries(session):
    return {e.slot_start: e for e in session.scalars(select(Entry))}


def test_ceil_slot():
    assert ceil_slot(at(10)) == at(10)
    assert ceil_slot(at(10, 1)) == at(10, 15)
    assert ceil_slot(at(10, 44)) == at(10, 45)


def test_snooze_covers_current_slot_and_rounds_up(seeded):
    s = create_snooze(seeded, at(10, 7), at(10, 37), TZ)
    assert (s.start, s.end) == (at(10), at(10, 45))
    # No reminders for 10:00, 10:15, 10:30; back at 10:45.
    assert build_reminder(seeded, at(10, 15), TZ, "http://x") is None
    assert build_reminder(seeded, at(10, 45), TZ, "http://x") is None
    assert build_reminder(seeded, at(11), TZ, "http://x") is not None


def test_snooze_validation(seeded):
    with pytest.raises(ValidationError):
        create_snooze(seeded, at(10), at(10) + timedelta(hours=25), TZ)
    with pytest.raises(ValidationError):
        create_snooze(seeded, at(10, 7), at(9), TZ)
    with pytest.raises(ValidationError):
        create_snooze(seeded, at(10), at(11), TZ, category_id=999)


def test_until_time_today_or_tomorrow():
    assert snooze_end_for_until(time(18), at(10), TZ) == at(18)
    assert snooze_end_for_until(time(8), at(10), TZ) == at(8, day=18)


def test_prefill_only_fills_ended_awake_unlogged_slots(seeded):
    gym, work = cat_id(seeded, "Exercise"), cat_id(seeded, "Deep work")
    create_snooze(seeded, at(18, 2), at(20), TZ, category_id=gym)
    log_slot(seeded, at(18, 15), work, "logged myself", "manual", at(18, 20))

    assert apply_snooze_prefills(seeded, at(18, 50), TZ) == 2  # 18:00, 18:30; 18:45 in progress
    got = entries(seeded)
    assert got[at(18)].category_id == gym and got[at(18)].source == "snooze"
    assert got[at(18, 15)].category_id == work  # never overwritten
    assert at(18, 45) not in got

    assert apply_snooze_prefills(seeded, at(18, 50), TZ) == 0  # idempotent
    assert apply_snooze_prefills(seeded, at(21), TZ) == 5  # 18:45 .. 19:45
    assert len(entries(seeded)) == 8


def test_prefill_skips_sleep(seeded):
    rest = cat_id(seeded, "Rest")
    create_snooze(seeded, at(22), at(23, 30), TZ, category_id=rest)
    apply_snooze_prefills(seeded, at(23, 45), TZ)
    assert sorted(entries(seeded)) == [at(22), at(22, 15), at(22, 30), at(22, 45)]


def test_snooze_without_category_leaves_gaps(seeded):
    create_snooze(seeded, at(18), at(20), TZ)
    assert apply_snooze_prefills(seeded, at(21), TZ) == 0
    assert entries(seeded) == {}


def test_end_now_keeps_filled_part_and_unsnoozes_current_slot(seeded):
    gym = cat_id(seeded, "Exercise")
    create_snooze(seeded, at(18), at(20), TZ, category_id=gym)
    assert end_snooze(seeded, at(18, 40), TZ) is True
    assert sorted(entries(seeded)) == [at(18), at(18, 15)]
    s = seeded.scalars(select(Snooze)).one()
    assert s.end == at(18, 30)
    assert active_snooze(seeded, at(18, 40)) is None
    # Asked about 18:30 again, and nothing more is pre-filled later.
    assert build_reminder(seeded, at(18, 45), TZ, "http://x") is not None
    apply_snooze_prefills(seeded, at(21), TZ)
    assert len(entries(seeded)) == 2


def test_end_now_in_first_slot_deletes_snooze(seeded):
    create_snooze(seeded, at(18, 2), at(20), TZ)
    end_snooze(seeded, at(18, 10), TZ)
    assert seeded.scalars(select(Snooze)).all() == []
    assert end_snooze(seeded, at(18, 10), TZ) is False


def test_new_snooze_replaces_active_one(seeded):
    create_snooze(seeded, at(18), at(20), TZ)
    create_snooze(seeded, at(18, 40), at(22), TZ)
    snoozes = seeded.scalars(select(Snooze).order_by(Snooze.start)).all()
    assert [(s.start, s.end) for s in snoozes] == [(at(18), at(18, 30)), (at(18, 30), at(22))]
    assert active_snooze(seeded, at(19)).end == at(22)


# --- web ------------------------------------------------------------------
# The web client's "now" is 14:07 on 17 Dec.


def test_web_quick_snooze_and_end(client):
    r = client.post("/snooze", data={"minutes": "60", "category_id": "3", "next": "/log"})
    assert r.status_code == 200
    assert "Snoozed until <strong>15:15</strong>" in r.text
    assert "Exercise" in r.text
    r = client.post("/snooze/end", data={"next": "/day"})
    assert r.url.path == "/day"
    assert "Snooze reminders" in r.text


def test_web_snooze_until(client):
    r = client.post("/snooze", data={"until": "18:00", "category_id": ""})
    assert "Snoozed until <strong>18:00</strong>" in r.text


def test_web_snooze_errors(client):
    assert client.post("/snooze", data={"minutes": "45"}).status_code == 400
    assert client.post("/snooze", data={}).status_code == 400
    assert client.post("/snooze", data={"until": "nope"}).status_code == 400


def test_web_snooze_next_cannot_leave_site(client):
    r = client.post(
        "/snooze", data={"minutes": "30", "next": "//evil.example"}, follow_redirects=False
    )
    assert r.headers["location"] == "/log"
