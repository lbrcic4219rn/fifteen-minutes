from datetime import datetime

from tests.conftest import TZ


def key(hh, mm=0, day=17):
    from app.web import slot_key

    return slot_key(datetime(2026, 12, day, hh, mm, tzinfo=TZ))


# --- /api/log (ntfy buttons) ----------------------------------------------


def test_api_log(client):
    r = client.post("/api/log", json={"slot": key(10), "category_id": 1})
    assert r.status_code == 200
    assert r.json() == {"ok": True, "slot": key(10), "category": "Deep work"}
    r = client.get(f"/log?slot={key(10, 15)}")
    assert "Same as before" in r.text


def test_api_log_errors_are_json(client):
    r = client.post("/api/log", json={"slot": key(15), "category_id": 1})  # future
    assert r.status_code == 400
    assert r.json()["ok"] is False
    r = client.post("/api/log", json={"slot": key(10), "category_id": 999})
    assert r.status_code == 400
    r = client.post("/api/log", json={"slot": "garbage", "category_id": 1})
    assert r.status_code == 400


# --- settings -------------------------------------------------------------


def test_settings_page(client):
    r = client.get("/settings")
    assert r.status_code == 200
    assert "Tonight (Thu 17 Dec)" in r.text
    assert 'value="23:00"' in r.text
    assert "http://homelab:8000" in r.text


def test_change_default_sleep_window(client):
    r = client.post("/settings/sleep/default", data={"sleep_start": "00:30", "wake_time": "08:00"})
    assert "Default sleep window saved" in r.text
    # 23:00 is now awake, so the day view shows more awake slots (07:00-08:00 lost,
    # 23:00-00:00 gained, 00:00-00:30 of this morning gained).
    r = client.get("/day?date=2026-12-17")
    assert "/ 66 awake slots" in r.text


def test_tonight_override_and_remove(client):
    r = client.post(
        "/settings/sleep/override",
        data={"night": "2026-12-17", "sleep_start": "01:30", "wake_time": "09:00"},
    )
    assert "Override saved" in r.text
    assert "01:30 → 09:00" in r.text
    assert "🌙 Tonight: 01:30 →" in client.get("/log").text

    r = client.post("/settings/sleep/override/delete", data={"night": "2026-12-17"})
    assert "Override removed" in r.text
    assert "01:30 → 09:00" not in r.text


def test_bad_time_is_400(client):
    r = client.post("/settings/sleep/default", data={"sleep_start": "25:00", "wake_time": "07:00"})
    assert r.status_code == 400


def test_notify_test_reports_unreachable_ntfy(client, monkeypatch):
    monkeypatch.setenv("NTFY_URL", "http://127.0.0.1:9")  # nothing listens on the discard port
    from app.config import get_settings

    get_settings.cache_clear()
    r = client.post("/settings/notify-test")
    assert "Could not reach ntfy" in r.text
