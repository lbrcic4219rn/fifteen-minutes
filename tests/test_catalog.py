import csv
import io
from datetime import datetime

import pytest
from sqlalchemy import select

from app import catalog
from app.models import Category, Goal
from app.services import ValidationError, active_categories, fill_range, log_slot
from tests.conftest import TZ

NOW = datetime(2026, 12, 17, 14, 7, tzinfo=TZ)


def at(hh, mm=0, day=17):
    return datetime(2026, 12, day, hh, mm, tzinfo=TZ)


def cat(session, name):
    return session.scalars(select(Category).where(Category.name == name)).one()


# --- categories -----------------------------------------------------------


def test_create_category_goes_last(seeded):
    c = catalog.create_category(seeded, "  Reading ", "📖", 1)
    assert (c.name, c.icon, c.score) == ("Reading", "📖", 1)
    assert catalog.all_categories(seeded)[-1].id == c.id


def test_category_color_follows_score(seeded):
    c = catalog.create_category(seeded, "Reading", "", 1)
    assert c.color == "var(--lvl-p1)"
    catalog.update_category(seeded, c.id, "Reading", "", -2)
    assert c.color == "var(--lvl-n2)"


@pytest.mark.parametrize(
    ("name", "icon", "score"),
    [
        ("", "", 0),
        ("x" * 61, "", 0),
        ("Ok", "", 3),
        ("Ok", "", -3),
        ("deep WORK", "", 0),  # duplicate, case-insensitive
        ("Ok", "🙂" * 17, 0),
    ],
)
def test_create_category_validation(seeded, name, icon, score):
    with pytest.raises(ValidationError):
        catalog.create_category(seeded, name, icon, score)


def test_update_category_can_keep_its_own_name(seeded):
    work = cat(seeded, "Deep work")
    catalog.update_category(seeded, work.id, "Deep work", "🧠", 1)
    assert (work.icon, work.score) == ("🧠", 1)
    with pytest.raises(ValidationError):
        catalog.update_category(seeded, work.id, "Learning", "", 1)


def test_move_category(seeded):
    names = lambda: [c.name for c in catalog.all_categories(seeded)]  # noqa: E731
    before = names()
    catalog.move_category(seeded, cat(seeded, "Learning").id, -1)
    assert names()[:2] == ["Learning", "Deep work"]
    catalog.move_category(seeded, cat(seeded, "Learning").id, -1)  # already first: no-op
    assert names()[:2] == ["Learning", "Deep work"]
    catalog.move_category(seeded, cat(seeded, "Learning").id, 1)
    assert names() == before


def test_archive_hides_from_logging_but_keeps_entries(seeded):
    social = cat(seeded, "Social media")
    log_slot(seeded, at(10), social.id, "", "manual", NOW)
    catalog.set_archived(seeded, social.id, True)
    assert social.id not in [c.id for c in active_categories(seeded)]
    catalog.set_archived(seeded, social.id, False)
    assert social.id in [c.id for c in active_categories(seeded)]


def test_cannot_archive_last_active_category(seeded):
    cats = catalog.all_categories(seeded)
    for c in cats[1:]:
        catalog.set_archived(seeded, c.id, True)
    with pytest.raises(ValidationError):
        catalog.set_archived(seeded, cats[0].id, True)


def test_delete_only_unused_category_and_its_goals(seeded):
    chores, rest = cat(seeded, "Chores"), cat(seeded, "Rest")
    seeded.add(Goal(category_id=chores.id, period="week", comparator="gte", hours=2))
    seeded.commit()
    log_slot(seeded, at(10), rest.id, "", "manual", NOW)
    with pytest.raises(ValidationError):
        catalog.delete_category(seeded, rest.id)
    catalog.delete_category(seeded, chores.id)
    seeded.expire_all()
    assert seeded.get(Category, chores.id) is None
    assert seeded.scalars(select(Goal)).all() == []


# --- goals ----------------------------------------------------------------


def test_goal_lifecycle(seeded):
    work = cat(seeded, "Deep work")
    g = catalog.create_goal(seeded, work.id, "gte", 20, "week")
    catalog.set_goal_active(seeded, g.id, False)
    assert not g.active
    catalog.delete_goal(seeded, g.id)
    assert catalog.all_goals(seeded) == []


@pytest.mark.parametrize(
    ("comparator", "hours", "period"),
    [
        ("eq", 1, "week"),
        ("gte", 0, "week"),
        ("gte", -1, "day"),
        ("gte", 1, "year"),
        ("gte", 1e6, "day"),
    ],
)
def test_goal_validation(seeded, comparator, hours, period):
    with pytest.raises(ValidationError):
        catalog.create_goal(seeded, cat(seeded, "Rest").id, comparator, hours, period)


# --- export ---------------------------------------------------------------


def read_csv(chunks):
    return list(csv.reader(io.StringIO("".join(chunks))))


def test_export_csv(seeded):
    work = cat(seeded, "Deep work")
    fill_range(seeded, at(9), at(9, 15), work.id, "=SUM(A1)", TZ, NOW)
    log_slot(seeded, at(10, day=16), work.id, "plain, with comma", "manual", NOW)
    rows = read_csv(catalog.export_csv(seeded, TZ, None, None))
    assert rows[0] == catalog.CSV_COLUMNS
    assert rows[1] == [
        "2026-12-16",
        "10:00",
        "10:15",
        "2026-12-16T09:00:00Z",
        "Deep work",
        "2",
        "plain, with comma",
        "manual",
    ]
    assert rows[2][6] == "'=SUM(A1)"  # formula neutralised
    assert len(rows) == 4

    only_17th = read_csv(catalog.export_csv(seeded, TZ, at(0), at(0, day=18)))
    assert len(only_17th) == 3


# --- web ------------------------------------------------------------------


def test_categories_page_and_add_edit(client):
    r = client.get("/settings/categories")
    assert r.status_code == 200 and "Deep work" in r.text
    assert 'type="color"' not in r.text  # color comes from the score
    r = client.post("/settings/categories", data={"name": "Reading", "icon": "📖", "score": "1"})
    assert "Added Reading" in r.text
    assert "Log as Reading" in client.get("/log?slot=2026-12-17T09:00Z").text
    r = client.post("/settings/categories", data={"name": "reading", "score": "1"})
    assert r.status_code == 400


def test_goals_page_and_dashboard(client):
    r = client.post(
        "/settings/goals",
        data={"category_id": "1", "comparator": "gte", "hours": "20", "period": "week"},
    )
    assert "Goal added" in r.text
    assert "at least" in r.text
    assert "≥ 20 h this week" in client.get("/dashboard").text


def test_export_endpoint(client):
    client.post("/api/log", json={"slot": "2026-12-17T09:00Z", "category_id": 1})
    r = client.get("/settings/export.csv?start=2026-12-17&end=2026-12-17")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/csv")
    assert "fifteen-minutes-2026-12-17-2026-12-17.csv" in r.headers["content-disposition"]
    assert "2026-12-17,10:00,10:15" in r.text
    assert client.get("/settings/export.csv?start=nope").status_code == 400
