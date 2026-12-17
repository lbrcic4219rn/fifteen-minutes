from datetime import datetime

from tests.conftest import TZ


def key(hh, mm=0, day=17):
    from app.web import slot_key

    return slot_key(datetime(2026, 12, day, hh, mm, tzinfo=TZ))


def test_root_redirects_to_log(client):
    r = client.get("/", follow_redirects=False)
    assert r.status_code == 307
    assert r.headers["location"] == "/log"


def test_log_page_shows_oldest_pending_slot(client):
    r = client.get("/log")
    assert r.status_code == 200
    assert "14:00–14:15" in r.text  # yesterday 14:00 is the oldest pending in the last 24h
    assert "Deep work" in r.text


def test_log_submit_then_same_as_before(client):
    r = client.post("/log", data={"slot": key(10), "category_id": "1", "note": "focus"})
    assert r.status_code == 200  # followed redirect
    assert "logged as" in r.text
    r = client.get(f"/log?slot={key(10, 15)}")
    assert "Same as before" in r.text
    assert "Deep work" in r.text


def test_log_future_slot_is_400(client):
    r = client.post("/log", data={"slot": key(15), "category_id": "1"})
    assert r.status_code == 400
    assert "hasn&#39;t started" in r.text or "hasn't started" in r.text


def test_bad_slot_is_400(client):
    assert client.get("/log?slot=nonsense").status_code == 400
    assert client.get("/log?slot=2026-12-17T10:05Z").status_code == 400


def test_day_view_fill_and_clear(client):
    r = client.post(
        "/day/fill",
        data={"first": key(9), "last": key(9, 45), "category_id": "2", "day": "2026-12-17"},
    )
    assert r.status_code == 200
    assert "4 / 64 awake slots logged" in r.text

    r = client.post("/day/clear", data={"first": key(9), "last": key(9, 15), "day": "2026-12-17"})
    assert "2 / 64 awake slots logged" in r.text


def test_day_view_navigation(client):
    r = client.get("/day?date=2026-12-16")
    assert r.status_code == 200
    assert "Wednesday 16 Dec" in r.text
    assert 'href="/day?date=2026-12-17"' in r.text
    assert client.get("/day?date=bad").status_code == 400


def test_healthz_and_icons(client):
    assert client.get("/healthz").json() == {"ok": True}
    r = client.get("/favicon.ico", follow_redirects=False)
    assert r.headers["location"] == "/static/icons/icon.svg"
    assert client.get("/static/manifest.webmanifest").json()["start_url"] == "/log"
    assert client.get("/static/icons/apple-touch-icon.png").status_code == 200
