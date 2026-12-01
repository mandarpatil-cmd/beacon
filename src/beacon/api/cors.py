"""CORS with different rules for ingest and for reading.

* Ingest (`/v1/events`) is open to every origin. The tracker runs on customers' sites,
  and the per-site Origin allowlist is enforced inside the endpoint, where the site is
  known. CORS headers alone could not express "the origins of the site this key belongs
  to".
* Everything else (the read API) allows only the configured origins, such as a dashboard.
"""

from starlette.middleware.cors import CORSMiddleware
from starlette.types import ASGIApp, Receive, Scope, Send

INGEST_PATH = "/v1/events"


class SplitCORSMiddleware:
    def __init__(self, app: ASGIApp, read_origins: list[str]) -> None:
        self._ingest = CORSMiddleware(
            app,
            allow_origins=["*"],
            allow_methods=["POST"],
            allow_headers=["Content-Type"],
            max_age=86400,
        )
        self._read = CORSMiddleware(
            app,
            allow_origins=read_origins,
            allow_methods=["GET"],
            allow_headers=["Authorization"],
            expose_headers=["X-Request-ID"],
            max_age=600,
        )

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        handler = self._ingest if scope.get("path") == INGEST_PATH else self._read
        await handler(scope, receive, send)
