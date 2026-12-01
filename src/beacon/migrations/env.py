"""Alembic environment (async, asyncpg).

The database URL comes from `config.attributes["database_url"]` (tests) or from
BEACON_DATABASE_URL via Settings, so there is exactly one place to configure it.
"""

import asyncio

from alembic import context
from sqlalchemy import pool
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import create_async_engine

from beacon.schema import metadata

config = context.config


def _database_url() -> str:
    url = config.attributes.get("database_url")
    if isinstance(url, str):
        return url
    from beacon.config import Settings
    from beacon.logs import configure_logging

    settings = Settings()  # values come from BEACON_* environment variables
    configure_logging(settings.log_level, settings.log_format)
    return settings.database_url.get_secret_value()


def _include_name(name: str | None, type_: str, parent_names: object) -> bool:
    """Autogenerate compares only our own objects in `public`.

    TimescaleDB keeps chunks, compressed chunks and continuous-aggregate materialisations in
    its own schemas, and continuous aggregates are views, which Alembic does not reflect.
    """
    if type_ == "schema":
        return name in (None, "public")
    return True


def _run(connection: Connection) -> None:
    context.configure(
        connection=connection,
        target_metadata=metadata,
        include_name=_include_name,
        # Each migration commits on its own, so a failure leaves the database at the
        # last good revision instead of rolling back everything.
        transaction_per_migration=True,
    )
    with context.begin_transaction():
        context.run_migrations()


async def _run_online() -> None:
    engine = create_async_engine(_database_url(), poolclass=pool.NullPool)
    try:
        async with engine.connect() as connection:
            await connection.run_sync(_run)
    finally:
        await engine.dispose()


if context.is_offline_mode():
    context.configure(url=_database_url(), target_metadata=metadata, literal_binds=True)
    with context.begin_transaction():
        context.run_migrations()
else:
    asyncio.run(_run_online())
