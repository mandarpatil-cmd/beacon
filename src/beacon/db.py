"""Database engines.

Two pools, sized independently:

* the **write** pool serves ingest, which is short and latency-sensitive;
* the **read** pool serves stats queries, which may be slow, so they get a tighter
  server-side `statement_timeout` and can never starve ingest of connections.

Connection math: every API replica opens at most `write_pool_size + read_pool_size`
connections (`max_overflow=0`, so the limit is hard). Keep
`replicas * (write + read) + migrate + CLI + superuser reserve (3)` below Postgres's
`max_connections`. In the compose setup `timescaledb-tune` sizes `max_connections` to the
container's 2 GB limit, which gives 25, not Postgres's usual 100. Hence 5 + 5 per replica:
two replicas (20) still leave room for a migration and a CLI session.

We use SQLAlchemy Core (not the ORM): analytics is set-based SQL, so an identity map and
unit-of-work would add overhead without adding value.
"""

from dataclasses import dataclass
from datetime import timedelta

from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from beacon.config import Settings


def _create_engine(
    url: str, *, pool_size: int, statement_timeout: timedelta, name: str
) -> AsyncEngine:
    return create_async_engine(
        url,
        pool_size=pool_size,
        max_overflow=0,
        pool_timeout=5,
        # A cheap round-trip that transparently replaces connections killed by a DB restart.
        pool_pre_ping=True,
        connect_args={
            "server_settings": {
                "statement_timeout": str(int(statement_timeout.total_seconds() * 1000)),
                "application_name": f"beacon-{name}",
                # All bucketing (time_bucket, ::date) is defined in UTC.
                "timezone": "UTC",
            }
        },
    )


@dataclass(frozen=True, slots=True)
class Database:
    write: AsyncEngine
    read: AsyncEngine

    @classmethod
    def from_settings(cls, settings: Settings) -> "Database":
        url = settings.database_url.get_secret_value()
        return cls(
            write=_create_engine(
                url,
                pool_size=settings.write_pool_size,
                statement_timeout=settings.write_statement_timeout,
                name="write",
            ),
            read=_create_engine(
                url,
                pool_size=settings.read_pool_size,
                statement_timeout=settings.read_statement_timeout,
                name="read",
            ),
        )

    async def dispose(self) -> None:
        await self.write.dispose()
        await self.read.dispose()
