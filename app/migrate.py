"""Run Alembic migrations programmatically (used at app startup and in tests)."""

from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import Engine

ROOT = Path(__file__).resolve().parent.parent


def upgrade_db(engine: Engine) -> None:
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "migrations"))
    # migrations/env.py opens its own connection: it has to switch SQLite's foreign
    # keys off before any transaction starts, which a connection handed over from
    # engine.begin() would already be inside.
    cfg.attributes["engine"] = engine
    command.upgrade(cfg, "head")
