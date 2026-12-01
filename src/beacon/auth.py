"""Authenticating API keys, with an in-process cache.

Lookups use the **write** pool: ingest authenticates on every request, and it must not
queue behind slow dashboard queries on the read pool.

The cache stores the key's *record* (including its hash) by prefix, so a wrong secret
with a valid prefix still fails `verify_key` on every request. Only found keys are
cached, so a key created a moment ago works immediately. The trade-off: revoking a key
takes effect within one TTL (60 s by default), not instantly.
"""

import uuid
from dataclasses import dataclass

from sqlalchemy.ext.asyncio import AsyncEngine

from beacon.keys import KeyKind, parse_key, verify_key
from beacon.sites import KeyRecord, find_active_key
from beacon.ttlcache import TTLCache


@dataclass(frozen=True, slots=True)
class Principal:
    site_id: uuid.UUID
    kind: KeyKind
    allowed_origins: tuple[str, ...]


class KeyAuthenticator:
    def __init__(self, engine: AsyncEngine, cache: TTLCache[str, KeyRecord] | None = None) -> None:
        self._engine = engine
        self._cache = cache if cache is not None else TTLCache(ttl_seconds=60, max_entries=10_000)

    async def authenticate(self, plaintext: str, kind: KeyKind) -> Principal | None:
        parsed = parse_key(plaintext)
        if parsed is None or parsed.kind != kind:
            return None
        record = self._cache.get(parsed.prefix)
        if record is None:
            async with self._engine.connect() as conn:
                record = await find_active_key(conn, parsed.prefix)
            if record is None:
                return None
            self._cache.set(parsed.prefix, record)
        if not verify_key(plaintext, record.key_hash):
            return None
        return Principal(record.site_id, record.kind, record.allowed_origins)
