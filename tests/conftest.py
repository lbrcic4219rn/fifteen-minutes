import pytest
from sqlalchemy.orm import Session

from app.db import make_engine
from app.migrate import upgrade_db


@pytest.fixture
def session(tmp_path) -> Session:
    engine = make_engine(f"sqlite:///{tmp_path / 'test.db'}")
    upgrade_db(engine)
    with Session(engine, expire_on_commit=False) as s:
        yield s
    engine.dispose()
