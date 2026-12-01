"""Sites and API keys: database operations shared by the CLI and authentication."""

import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from urllib.parse import urlsplit

from sqlalchemy import Row, func, insert, select, update
from sqlalchemy.ext.asyncio import AsyncConnection

from beacon.keys import GeneratedKey, KeyKind, generate_key
from beacon.schema import api_keys, sites


@dataclass(frozen=True, slots=True)
class Site:
    id: uuid.UUID
    name: str
    domain: str
    allowed_origins: tuple[str, ...]
    created_at: datetime


@dataclass(frozen=True, slots=True)
class KeyRecord:
    """What authentication needs to know about an active key."""

    site_id: uuid.UUID
    kind: KeyKind
    key_hash: bytes
    allowed_origins: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class KeyInfo:
    prefix: str
    kind: KeyKind
    created_at: datetime
    revoked_at: datetime | None


def normalize_domain(domain: str) -> str:
    domain = domain.strip().lower().removeprefix("www.")
    if not domain or "/" in domain or ":" in domain or " " in domain:
        raise ValueError(f"not a bare domain name: {domain!r}")
    return domain


def normalize_origin(origin: str) -> str:
    """`https://Example.com:443/` -> `https://example.com`; browsers send exactly this form."""
    parts = urlsplit(origin.strip())
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise ValueError(f"not an http(s) origin: {origin!r}")
    if parts.path not in ("", "/") or parts.query or parts.fragment:
        raise ValueError(f"an origin has no path, query or fragment: {origin!r}")
    default_port = 443 if parts.scheme == "https" else 80
    port = f":{parts.port}" if parts.port and parts.port != default_port else ""
    return f"{parts.scheme}://{parts.hostname}{port}"


def _site(row: Row[Any]) -> Site:
    return Site(
        id=row.id,
        name=row.name,
        domain=row.domain,
        allowed_origins=tuple(row.allowed_origins),
        created_at=row.created_at,
    )


async def create_site(
    conn: AsyncConnection, name: str, domain: str, allowed_origins: list[str] | None = None
) -> Site:
    domain = normalize_domain(domain)
    origins = allowed_origins or [f"https://{domain}"]
    row = (
        await conn.execute(
            insert(sites)
            .values(
                name=name.strip(),
                domain=domain,
                allowed_origins=sorted({normalize_origin(o) for o in origins}),
            )
            .returning(sites)
        )
    ).one()
    return _site(row)


async def list_sites(conn: AsyncConnection) -> list[Site]:
    rows = await conn.execute(select(sites).order_by(sites.c.created_at))
    return [_site(row) for row in rows]


async def get_site(conn: AsyncConnection, site_id: uuid.UUID) -> Site | None:
    row = (await conn.execute(select(sites).where(sites.c.id == site_id))).one_or_none()
    return None if row is None else _site(row)


async def create_api_key(conn: AsyncConnection, site_id: uuid.UUID, kind: KeyKind) -> GeneratedKey:
    key = generate_key(kind)
    await conn.execute(
        insert(api_keys).values(
            site_id=site_id, kind=kind.value, prefix=key.prefix, key_hash=key.key_hash
        )
    )
    return key


async def list_api_keys(conn: AsyncConnection, site_id: uuid.UUID) -> list[KeyInfo]:
    rows = await conn.execute(
        select(api_keys.c.prefix, api_keys.c.kind, api_keys.c.created_at, api_keys.c.revoked_at)
        .where(api_keys.c.site_id == site_id)
        .order_by(api_keys.c.created_at)
    )
    return [KeyInfo(r.prefix, KeyKind(r.kind), r.created_at, r.revoked_at) for r in rows]


async def revoke_api_key(conn: AsyncConnection, prefix: str) -> bool:
    result = await conn.execute(
        update(api_keys)
        .where(api_keys.c.prefix == prefix, api_keys.c.revoked_at.is_(None))
        .values(revoked_at=func.now())
    )
    return result.rowcount == 1


async def find_active_key(conn: AsyncConnection, prefix: str) -> KeyRecord | None:
    row = (
        await conn.execute(
            select(
                api_keys.c.site_id, api_keys.c.kind, api_keys.c.key_hash, sites.c.allowed_origins
            )
            .join(sites, sites.c.id == api_keys.c.site_id)
            .where(api_keys.c.prefix == prefix, api_keys.c.revoked_at.is_(None))
        )
    ).one_or_none()
    if row is None:
        return None
    return KeyRecord(
        site_id=row.site_id,
        kind=KeyKind(row.kind),
        key_hash=row.key_hash,
        allowed_origins=tuple(row.allowed_origins),
    )
