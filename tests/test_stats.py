from datetime import date, datetime

import pytest
from sqlalchemy import select

from app.charts import trend_chart
from app.models import Category, Goal
from app.services import fill_range
from app.stats import (
    build_dashboard,
    goal_progress,
    load_widgets,
    period_bounds,
    save_widgets,
    score_to_pct,
)
from tests.conftest import TZ


def at(hh, mm=0, day=17):
    return datetime(2026, 12, day, hh, mm, tzinfo=TZ)


NOW = at(14, 7)


def cat(session, name):
    return session.scalars(select(Category).where(Category.name == name)).one()


def fill(session, first, last, name):
    fill_range(session, first, last, cat(session, name).id, "", TZ, NOW)


def test_score_to_pct():
    assert score_to_pct(-2) == 0
    assert score_to_pct(0) == 50
    assert score_to_pct(2) == 100


def test_day_stats(seeded):
    fill(seeded, at(8), at(9, 45), "Deep work")  # 8 slots, +2
    fill(seeded, at(10), at(10, 45), "Social media")  # 4 slots, -2
    dash = build_dashboard(seeded, date(2026, 12, 17), date(2026, 12, 17), TZ, NOW)
    [day] = dash.days
    # Awake 07:00 until 14:00 (the 14:00 slot is still in progress) = 28 slots.
    assert day.awake == 28
    assert day.logged == 12
    assert day.score == pytest.approx(score_to_pct((8 * 2 - 4 * 2) / 12))
    assert day.productive_hours == 2
    assert day.coverage == pytest.approx(100 * 12 / 28)
    assert dash.score == day.score


def test_category_totals_sorted(seeded):
    fill(seeded, at(8), at(8, 15), "Exercise")
    fill(seeded, at(9), at(10), "Meeting")
    dash = build_dashboard(seeded, date(2026, 12, 17), date(2026, 12, 17), TZ, NOW)
    assert [(c.category.name, c.hours) for c in dash.categories] == [
        ("Meeting", 1.25),
        ("Exercise", 0.5),
    ]


def test_rolling_average_uses_days_before_range(seeded):
    fill(seeded, at(8, day=14), at(8, 45, day=14), "Deep work")  # 4 slots +2 on the 14th
    fill(seeded, at(8), at(8, 45), "Social media")  # 4 slots -2 on the 17th
    dash = build_dashboard(seeded, date(2026, 12, 16), date(2026, 12, 17), TZ, NOW)
    assert [d.day.day for d in dash.days] == [16, 17]
    assert dash.days[0].score is None
    assert dash.days[0].rolling == 100  # only the 14th so far
    assert dash.days[1].rolling == 50  # 4×(+2) and 4×(-2)


def test_heatmap(seeded):
    fill(seeded, at(8), at(8), "Deep work")
    dash = build_dashboard(seeded, date(2026, 12, 16), date(2026, 12, 17), TZ, NOW)
    assert dash.heat_columns[0] == "07:00"
    assert dash.heat_columns[-1] == "22:45"
    assert len(dash.heat_columns) == 64
    today = dash.heat_rows[1].cells
    states = {c.state for c in today}
    assert states == {"empty", "logged", "future"}
    logged = [c for c in today if c.state == "logged"]
    assert len(logged) == 1 and logged[0].category == "Deep work" and logged[0].score == 2


def test_long_range_is_capped(seeded):
    dash = build_dashboard(seeded, date(2020, 1, 1), date(2026, 12, 17), TZ, NOW)
    assert len(dash.days) == 366


def test_trend_chart_geometry(seeded):
    fill(seeded, at(8, day=15), at(8, day=15), "Deep work")
    dash = build_dashboard(seeded, date(2026, 12, 14), date(2026, 12, 17), TZ, NOW)
    chart = trend_chart(dash.days)
    assert len(chart.bands) == 4
    assert chart.dots == [type(chart.dots[0])(x=37.5, y=0)]  # day 2 of 4, score 100
    # Rolling line starts on the 15th and continues to the 17th.
    assert chart.rolling_path.startswith("M37.500,0.000")
    assert chart.rolling_path.count("L") == 2


def test_period_bounds():
    start, end, label = period_bounds("week", NOW, TZ)  # Thu 17 Dec
    assert start == datetime(2026, 12, 14, tzinfo=TZ)
    assert end == datetime(2026, 12, 21, tzinfo=TZ)
    assert label == "this week"
    start, end, _ = period_bounds("month", NOW, TZ)
    assert (start, end) == (datetime(2026, 12, 1, tzinfo=TZ), datetime(2027, 1, 1, tzinfo=TZ))


def test_goal_progress_statuses(seeded):
    work, social = cat(seeded, "Deep work"), cat(seeded, "Social media")
    seeded.add_all(
        [
            Goal(category_id=work.id, period="day", comparator="gte", hours=2),
            Goal(category_id=work.id, period="week", comparator="gte", hours=40),
            Goal(category_id=social.id, period="day", comparator="lte", hours=1),
        ]
    )
    seeded.commit()
    fill(seeded, at(8), at(9, 45), "Deep work")  # 2 h
    fill(seeded, at(10), at(10, 45), "Social media")  # 1 h
    by_key = {(g.goal.period, g.goal.comparator): g for g in goal_progress(seeded, NOW, TZ)}
    assert by_key[("day", "gte")].status == "done"
    assert by_key[("week", "gte")].status == "behind"  # 2 of 40 h, Thursday afternoon
    assert by_key[("day", "lte")].status == "close"
    fill(seeded, at(11), at(11), "Social media")
    by_key = {(g.goal.period, g.goal.comparator): g for g in goal_progress(seeded, NOW, TZ)}
    assert by_key[("day", "lte")].status == "over"
    assert by_key[("day", "lte")].pct == 100


def test_widget_toggles(seeded):
    assert all(load_widgets(seeded).values())
    save_widgets(seeded, {"heatmap", "goals"})
    w = load_widgets(seeded)
    assert w["heatmap"] and w["goals"] and not w["score_trend"]


# --- web ------------------------------------------------------------------


def test_dashboard_presets(client):
    for preset in ("today", "7d", "30d", "90d"):
        r = client.get(f"/dashboard?range={preset}")
        assert r.status_code == 200, preset
    assert "Pick a range of 2 days" in client.get("/dashboard?range=today").text


def test_dashboard_custom_and_errors(client):
    r = client.get("/dashboard?range=custom&start=2026-12-10&end=2026-12-12")
    assert "10 Dec – 12 Dec 2026" in r.text
    assert client.get("/dashboard?range=custom&start=bad").status_code == 400
    assert client.get("/dashboard?range=forever").status_code == 400


def test_dashboard_shows_logged_data(client):
    client.post(
        "/day/fill",
        data={
            "first": "2026-12-17T07:00Z",
            "last": "2026-12-17T07:45Z",
            "category_id": "1",
            "day": "2026-12-17",
        },
    )
    r = client.get("/dashboard?range=7d")
    assert "💻 Deep work" in r.text
    assert 'class="cell lvl2"' in r.text


def test_dashboard_widget_toggle_round_trip(client):
    r = client.post("/dashboard/widgets", data={"heatmap": "1", "query": "range=30d"})
    assert r.url.query == b"range=30d" or r.url.query == "range=30d"
    assert "When you&#39;re productive" in r.text or "When you're productive" in r.text
    assert "Productivity score" not in r.text
