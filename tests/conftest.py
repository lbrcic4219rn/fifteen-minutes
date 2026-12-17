from datetime import datetime
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import get_engine, make_engine
from app.migrate import upgrade_db
from app.seed import seed_defaults

TZ = ZoneInfo("Europe/Belgrade")
# A fixed "now" for web tests: Thursday 17 Dec 2026, 14:07 local.
NOW = datetime(2026, 12, 17, 14, 7, tzinfo=TZ)


@pytest.fixture
def session(tmp_path) -> Session:
    engine = make_engine(f"sqlite:///{tmp_path / 'test.db'}")
    upgrade_db(engine)
    with Session(engine, expire_on_commit=False) as s:
        yield s
    engine.dispose()


@pytest.fixture
def seeded(session) -> Session:
    seed_defaults(session)
    return session


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path / 'web.db'}")
    monkeypatch.setenv("TZ", "Europe/Belgrade")
    monkeypatch.setenv("REMINDERS_ENABLED", "false")
    monkeypatch.setenv("PUBLIC_URL", "http://homelab:8000")
    get_settings.cache_clear()
    get_engine.cache_clear()

    from app.main import create_app
    from app.web import get_now

    app = create_app()
    app.dependency_overrides[get_now] = lambda: NOW
    with TestClient(app) as c:
        yield c
    get_engine().dispose()
    get_settings.cache_clear()
    get_engine.cache_clear()
