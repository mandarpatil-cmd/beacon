"""`beacon`: manage sites and API keys.

There is deliberately no admin HTTP API: whoever can run this CLI already has database
access, so it adds no new attack surface. In Docker: `docker compose exec api beacon …`.
"""

import asyncio
import uuid
from collections.abc import Awaitable, Callable
from typing import Annotated

import typer
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncConnection

from beacon import sites
from beacon.config import Settings
from beacon.db import Database
from beacon.keys import KeyKind
from beacon.sites import normalize_origin

app = typer.Typer(help="Beacon: self-hosted, cookieless web analytics.", no_args_is_help=True)
site_app = typer.Typer(help="Create and list sites.", no_args_is_help=True)
key_app = typer.Typer(help="Create, list and revoke API keys.", no_args_is_help=True)
app.add_typer(site_app, name="site")
app.add_typer(key_app, name="key")


def _run[T](operation: Callable[[AsyncConnection], Awaitable[T]]) -> T:
    """Run one operation in a single transaction on a short-lived connection."""

    async def main() -> T:
        settings = Settings()  # values come from BEACON_* environment variables
        db = Database.from_settings(settings.model_copy(update={"write_pool_size": 1}))
        try:
            async with db.write.begin() as conn:
                return await operation(conn)
        finally:
            await db.dispose()

    return asyncio.run(main())


def _fail(message: str) -> typer.Exit:
    typer.secho(message, fg=typer.colors.RED, err=True)
    return typer.Exit(code=1)


@site_app.command("create")
def site_create(
    name: Annotated[str, typer.Argument(help="Display name, e.g. 'My Blog'.")],
    domain: Annotated[str, typer.Argument(help="Bare domain, e.g. example.com.")],
    origin: Annotated[
        list[str] | None,
        typer.Option(
            "--origin",
            help="Origin allowed to send events (repeatable). Default: https://<domain>.",
        ),
    ] = None,
) -> None:
    """Register a website."""
    try:
        site = _run(lambda conn: sites.create_site(conn, name, domain, origin))
    except ValueError as exc:
        raise _fail(str(exc)) from exc
    except IntegrityError as exc:
        raise _fail(f"A site with domain {domain!r} already exists.") from exc
    typer.echo(f"Created site {site.name} ({site.domain})")
    typer.echo(f"  id:      {site.id}")
    typer.echo(f"  origins: {', '.join(site.allowed_origins)}")


@site_app.command("list")
def site_list() -> None:
    """List all sites."""
    for site in _run(sites.list_sites):
        typer.echo(f"{site.id}  {site.domain:<30} {site.name}")


@key_app.command("create")
def key_create(
    site_id: Annotated[uuid.UUID, typer.Argument(help="The site's ID.")],
    kind: Annotated[KeyKind, typer.Option(help="write: send events; read: query stats.")],
) -> None:
    """Create an API key. It is shown once: store it now."""

    async def create(conn: AsyncConnection) -> str | None:
        if await sites.get_site(conn, site_id) is None:
            return None
        return (await sites.create_api_key(conn, site_id, kind)).plaintext

    plaintext = _run(create)
    if plaintext is None:
        raise _fail(f"No site with id {site_id}.")
    typer.echo(plaintext)
    typer.secho(
        "Store this key now: only its hash is kept, so it cannot be shown again.",
        fg=typer.colors.YELLOW,
        err=True,
    )


@key_app.command("list")
def key_list(site_id: Annotated[uuid.UUID, typer.Argument(help="The site's ID.")]) -> None:
    """List a site's keys (prefixes only)."""
    for key in _run(lambda conn: sites.list_api_keys(conn, site_id)):
        state = f"revoked {key.revoked_at:%Y-%m-%d}" if key.revoked_at else "active"
        typer.echo(f"{key.prefix}…  {key.kind:<5}  created {key.created_at:%Y-%m-%d}  {state}")


@key_app.command("revoke")
def key_revoke(
    prefix: Annotated[str, typer.Argument(help="The key's prefix, from `key list`.")],
) -> None:
    """Revoke a key. Running API replicas stop accepting it within the key cache TTL."""
    if not _run(lambda conn: sites.revoke_api_key(conn, prefix)):
        raise _fail(f"No active key with prefix {prefix!r}.")
    typer.echo(f"Revoked {prefix}…")


@app.command("demo-seed")
def demo_seed(
    public_url: Annotated[
        str, typer.Option(help="Where the dashboard and demo site are served (nginx).")
    ] = "http://localhost:8080",
) -> None:
    """Create a demo site with 30 days of synthetic traffic and print the dashboard link."""
    from beacon.demo import DemoSite, seed_demo  # lazily: only this command needs it

    async def main() -> DemoSite:
        settings = Settings()  # values come from BEACON_* environment variables
        db = Database.from_settings(settings.model_copy(update={"write_pool_size": 1}))
        try:
            return await seed_demo(db.write, origin=normalize_origin(public_url))
        finally:
            await db.dispose()

    demo = asyncio.run(main())
    base = public_url.rstrip("/")
    typer.echo(f"Seeded {demo.events_seeded:,} synthetic events (0 means already seeded).")
    typer.echo(f"Dashboard: {base}/#site={demo.site_id}&key={demo.read_key}")
    typer.echo(f"Demo site: {base}/demo/#key={demo.write_key}&api={base}")
