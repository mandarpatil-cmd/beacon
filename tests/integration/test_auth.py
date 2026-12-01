import uuid

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy.ext.asyncio import AsyncEngine

from beacon import sites
from beacon.api.deps import ReadAccess
from beacon.auth import KeyAuthenticator, Principal
from beacon.keys import KeyKind, parse_key
from beacon.ttlcache import TTLCache
from tests.helpers import TestSite, create_test_site


@pytest.fixture
async def site(engine: AsyncEngine) -> TestSite:
    return await create_test_site(engine)


def no_cache() -> TTLCache[str, sites.KeyRecord]:
    return TTLCache(ttl_seconds=0, max_entries=1)


async def test_valid_keys_authenticate_as_their_site_and_kind(
    engine: AsyncEngine, site: TestSite
) -> None:
    auth = KeyAuthenticator(engine)
    write = await auth.authenticate(site.write_key, KeyKind.WRITE)
    read = await auth.authenticate(site.read_key, KeyKind.READ)
    assert write == Principal(site.id, KeyKind.WRITE, (site.origin,))
    assert read is not None
    assert read.kind == KeyKind.READ


async def test_a_key_is_only_valid_for_its_own_kind(engine: AsyncEngine, site: TestSite) -> None:
    auth = KeyAuthenticator(engine)
    assert await auth.authenticate(site.write_key, KeyKind.READ) is None
    assert await auth.authenticate(site.read_key, KeyKind.WRITE) is None


async def test_a_wrong_secret_with_a_real_prefix_is_rejected_even_when_cached(
    engine: AsyncEngine, site: TestSite
) -> None:
    auth = KeyAuthenticator(engine)
    assert await auth.authenticate(site.write_key, KeyKind.WRITE) is not None  # now cached
    forged = site.write_key[:-4] + ("AAAA" if not site.write_key.endswith("AAAA") else "BBBB")
    assert await auth.authenticate(forged, KeyKind.WRITE) is None


async def test_unknown_and_malformed_keys_are_rejected(engine: AsyncEngine) -> None:
    auth = KeyAuthenticator(engine)
    assert await auth.authenticate("bcn_w_" + "x" * 43, KeyKind.WRITE) is None
    assert await auth.authenticate("not-a-key", KeyKind.WRITE) is None


async def test_revocation_applies_immediately_without_a_cache(
    engine: AsyncEngine, site: TestSite
) -> None:
    auth = KeyAuthenticator(engine, no_cache())
    parsed = parse_key(site.write_key)
    assert parsed is not None
    async with engine.begin() as conn:
        assert await sites.revoke_api_key(conn, parsed.prefix)
        assert not await sites.revoke_api_key(conn, parsed.prefix)  # already revoked
    assert await auth.authenticate(site.write_key, KeyKind.WRITE) is None


async def test_revocation_takes_up_to_one_cache_ttl_to_apply(
    engine: AsyncEngine, site: TestSite
) -> None:
    """Documented trade-off: a cached key keeps working until its cache entry expires."""
    auth = KeyAuthenticator(engine, TTLCache(ttl_seconds=60, max_entries=10))
    assert await auth.authenticate(site.write_key, KeyKind.WRITE) is not None
    parsed = parse_key(site.write_key)
    assert parsed is not None
    async with engine.begin() as conn:
        await sites.revoke_api_key(conn, parsed.prefix)
    assert await auth.authenticate(site.write_key, KeyKind.WRITE) is not None


async def test_read_access_dependency(engine: AsyncEngine, site: TestSite) -> None:
    other = await create_test_site(engine)
    app = FastAPI()
    app.state.authenticator = KeyAuthenticator(engine)

    @app.get("/v1/sites/{site_id}/probe")
    async def probe(principal: ReadAccess) -> dict[str, str]:
        return {"site": str(principal.site_id)}

    url = f"/v1/sites/{site.id}/probe"
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://t"
    ) as client:
        missing = await client.get(url)
        bad = await client.get(url, headers={"Authorization": "Bearer nope"})
        write_key = await client.get(url, headers={"Authorization": f"Bearer {site.write_key}"})
        other_site = await client.get(url, headers={"Authorization": f"Bearer {other.read_key}"})
        ok = await client.get(url, headers={"Authorization": f"Bearer {site.read_key}"})
        unknown_site = await client.get(
            f"/v1/sites/{uuid.uuid4()}/probe", headers={"Authorization": f"Bearer {site.read_key}"}
        )

    assert (missing.status_code, bad.status_code, write_key.status_code) == (401, 401, 401)
    assert missing.headers["www-authenticate"] == "Bearer"
    # Another site's valid key and a non-existent site look identical: no enumeration.
    assert other_site.status_code == unknown_site.status_code == 404
    assert ok.json() == {"site": str(site.id)}
