from logging.config import fileConfig

from alembic import context

from app.db import get_engine
from app.models import Base

config = context.config
if config.config_file_name is not None:
    # Keep uvicorn/app loggers alive when migrations run at startup.
    fileConfig(config.config_file_name, disable_existing_loggers=False)

target_metadata = Base.metadata


def run_migrations_offline() -> None:
    context.configure(
        url=str(get_engine().url),
        target_metadata=target_metadata,
        literal_binds=True,
        render_as_batch=True,
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    # A connection passed in programmatically (see app/migrate.py) takes precedence.
    connection = config.attributes.get("connection")
    if connection is not None:
        _run(connection)
    else:
        with get_engine().connect() as conn:
            _run(conn)


def _run(connection) -> None:
    context.configure(
        connection=connection,
        target_metadata=target_metadata,
        render_as_batch=True,  # SQLite needs batch mode for ALTER TABLE
    )
    with context.begin_transaction():
        context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
