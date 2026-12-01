"""Programmatic access to the Alembic migrations (used by tests and `/readyz`).

Operators run migrations with `alembic upgrade head` (the compose `migrate` service).
The API never changes the schema itself.
"""

from functools import cache

from alembic.config import Config
from alembic.script import ScriptDirectory

SCRIPT_LOCATION = "beacon:migrations"


def alembic_config(database_url: str | None = None) -> Config:
    """An Alembic config that needs no alembic.ini. `database_url` overrides the settings."""
    config = Config()
    config.set_main_option("script_location", SCRIPT_LOCATION)
    if database_url is not None:
        config.attributes["database_url"] = database_url
    return config


@cache
def head_revision() -> str:
    head = ScriptDirectory.from_config(alembic_config()).get_current_head()
    if head is None:  # pragma: no cover - only possible with an empty versions/ directory
        raise RuntimeError("no migrations found")
    return head
