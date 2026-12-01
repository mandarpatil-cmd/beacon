"""Operational endpoints: Prometheus metrics and the tracker script."""

import hashlib
from functools import cache
from importlib.resources import files

from fastapi import APIRouter, Request, Response
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest

from beacon.metrics import REGISTRY

router = APIRouter()


@router.get("/metrics", include_in_schema=False)
async def metrics() -> Response:
    return Response(generate_latest(REGISTRY), media_type=CONTENT_TYPE_LATEST)


@cache
def _tracker() -> tuple[bytes, str]:
    script = files("beacon").joinpath("static/beacon.js").read_bytes()
    return script, f'"{hashlib.sha256(script).hexdigest()[:16]}"'


@router.get(
    "/beacon.js",
    tags=["tracker"],
    summary="The tracking script",
    response_class=Response,
    responses={200: {"content": {"text/javascript": {}}}, 304: {"description": "Not modified"}},
)
async def tracker(request: Request) -> Response:
    script, etag = _tracker()
    # An hour of caching keeps the script off the request path for most page views, and the
    # ETag makes revalidation after that a tiny 304.
    headers = {"Cache-Control": "public, max-age=3600", "ETag": etag}
    if request.headers.get("if-none-match") == etag:
        return Response(status_code=304, headers=headers)
    return Response(script, media_type="text/javascript", headers=headers)
