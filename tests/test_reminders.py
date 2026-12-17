import json
from datetime import date, datetime, time

import httpx
from sqlalchemy import select

from app.config import Settings
from app.models import Category, Snooze
from app.notify import HttpAction, Message, ntfy_payload, publish
from app.reminders import build_reminder
from app.services import (
    current_night,
    fill_range,
    log_slot,
    set_sleep_override,
    top_categories,
)
from app.slots import SleepWindow
from tests.conftest import TZ

BASE = "http://homelab:8000"


def at(hh, mm=0, day=17):
    return datetime(2026, 12, day, hh, mm, tzinfo=TZ)


def cat_id(session, name):
    return session.scalars(select(Category.id).where(Category.name == name)).one()


# --- build_reminder -------------------------------------------------------


def test_reminder_for_slot_that_just_ended(seeded):
    msg = build_reminder(seeded, at(10, 15), TZ, BASE)
    assert msg is not None
    assert msg.message.startswith("What did you do 10:00–10:15?")
    assert msg.click == f"{BASE}/log?slot=2026-12-17T09:00Z"
    assert len(msg.actions) == 3
    assert all(a.url == f"{BASE}/api/log" for a in msg.actions)
    assert all(a.body["slot"] == "2026-12-17T09:00Z" for a in msg.actions)


def test_reminder_first_button_repeats_previous(seeded):
    work = cat_id(seeded, "Deep work")
    log_slot(seeded, at(9, 45), work, "", "manual", at(10, 15))
    msg = build_reminder(seeded, at(10, 15), TZ, BASE)
    assert msg.actions[0].label == "↻ Deep work"
    assert msg.actions[0].body["category_id"] == work
    # The other two buttons are different categories.
    others = [a.body["category_id"] for a in msg.actions[1:]]
    assert work not in others and len(set(others)) == 2


def test_no_reminder_when_logged(seeded):
    log_slot(seeded, at(10), cat_id(seeded, "Rest"), "", "manual", at(10, 15))
    assert build_reminder(seeded, at(10, 15), TZ, BASE) is None


def test_no_reminder_while_asleep(seeded):
    assert build_reminder(seeded, at(23, 30), TZ, BASE) is None
    assert build_reminder(seeded, at(3, 0), TZ, BASE) is None
    assert build_reminder(seeded, at(7, 15), TZ, BASE) is not None  # 07:00 slot is awake


def test_no_reminder_when_snoozed(seeded):
    seeded.add(Snooze(start=at(10), end=at(11)))
    seeded.commit()
    assert build_reminder(seeded, at(10, 15), TZ, BASE) is None
    assert build_reminder(seeded, at(11, 15), TZ, BASE) is not None


def test_reminder_respects_tonight_override(seeded):
    set_sleep_override(seeded, date(2026, 12, 17), SleepWindow(time(1), time(9)))
    assert build_reminder(seeded, at(23, 30), TZ, BASE) is not None
    assert build_reminder(seeded, at(1, 30, day=18), TZ, BASE) is None


def test_reminder_counts_other_pending(seeded):
    fill_range(seeded, at(7), at(9, 30), cat_id(seeded, "Rest"), "", TZ, at(10, 15))
    # Pending in the last 24h: yesterday 10:15-23:00 (51) + today 09:45 and 10:00 (2),
    # minus the slot being asked about.
    msg = build_reminder(seeded, at(10, 15), TZ, BASE)
    assert msg.message.endswith("(52 more unlogged)")


# --- top categories -------------------------------------------------------


def test_top_categories_by_usage_then_sort_order(seeded):
    now = at(12)
    social = cat_id(seeded, "Social media")
    eating = cat_id(seeded, "Eating")
    fill_range(seeded, at(8), at(9), social, "", TZ, now)  # 5 slots
    fill_range(seeded, at(10), at(10, 15), eating, "", TZ, now)  # 2 slots
    assert [c.id for c in top_categories(seeded, now, 2)] == [social, eating]
    picked = top_categories(seeded, now, 2, exclude={social})
    assert [c.name for c in picked] == ["Eating", "Deep work"]  # topped up by sort order


def test_top_categories_skips_archived(seeded):
    now = at(12)
    social = seeded.get(Category, cat_id(seeded, "Social media"))
    fill_range(seeded, at(8), at(9), social.id, "", TZ, now)
    social.archived = True
    seeded.commit()
    assert social.id not in [c.id for c in top_categories(seeded, now, 3)]


# --- ntfy client ----------------------------------------------------------


def test_ntfy_payload_shape():
    msg = Message(
        title="t",
        message="m",
        click="http://x/log",
        tags=["stopwatch"],
        actions=[
            HttpAction(f"b{i}", "http://x/api/log", {"slot": "s", "category_id": i})
            for i in range(5)
        ],
    )
    payload = ntfy_payload(msg, "topic")
    assert payload["topic"] == "topic"
    assert len(payload["actions"]) == 3  # capped at ntfy's limit
    action = payload["actions"][0]
    assert action["action"] == "http"
    assert action["method"] == "POST"
    assert json.loads(action["body"]) == {"slot": "s", "category_id": 0}
    assert action["clear"] is True


def test_publish_posts_json_with_token():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["auth"] = request.headers.get("authorization")
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json={"id": "abc"})

    settings = Settings(ntfy_url="http://ntfy:8080/", ntfy_topic="t", ntfy_token="tk_123")
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        publish(Message(title="a", message="b"), settings, client)
    assert seen["url"] == "http://ntfy:8080/"
    assert seen["auth"] == "Bearer tk_123"
    assert seen["body"] == {"topic": "t", "title": "a", "message": "b"}


# --- current night --------------------------------------------------------


def test_current_night():
    assert current_night(at(22), TZ) == date(2026, 12, 17)
    assert current_night(at(12), TZ) == date(2026, 12, 17)
    assert current_night(at(1, 30), TZ) == date(2026, 12, 16)
    assert current_night(at(11, 59), TZ) == date(2026, 12, 16)
