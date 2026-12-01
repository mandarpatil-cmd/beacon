"""Create (or delete) the site the k6 load test sends to. Runs inside the compose network.

python -m bench.http_setup            -> prints {"site_id", "key", "environment"} as JSON
python -m bench.http_setup --cleanup SITE_ID
"""

import asyncio
import json
import sys
import uuid

from sqlalchemy import delete
from sqlalchemy.ext.asyncio import create_async_engine

from beacon import sites
from beacon.config import Settings
from beacon.keys import KeyKind
from beacon.schema import events
from beacon.schema import sites as sites_table
from bench.environment import collect


async def create() -> None:
    engine = create_async_engine(Settings().database_url.get_secret_value())
    async with engine.begin() as conn:
        site = await sites.create_site(
            conn, "k6 load test", f"k6-{uuid.uuid4().hex[:8]}.example", ["https://k6.example"]
        )
        key = await sites.create_api_key(conn, site.id, KeyKind.WRITE)
        environment = await collect(conn)
    await engine.dispose()
    print(json.dumps({"site_id": str(site.id), "key": key.plaintext, "environment": environment}))


async def cleanup(site_id: uuid.UUID) -> None:
    engine = create_async_engine(Settings().database_url.get_secret_value())
    async with engine.begin() as conn:
        await conn.execute(delete(events).where(events.c.site_id == site_id))
        await conn.execute(delete(sites_table).where(sites_table.c.id == site_id))
    await engine.dispose()


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--cleanup":
        asyncio.run(cleanup(uuid.UUID(sys.argv[2])))
    else:
        asyncio.run(create())
