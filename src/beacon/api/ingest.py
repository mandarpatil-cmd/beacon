"""`POST /v1/events`: the endpoint the tracker calls from visitors' browsers."""

from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.exceptions import RequestValidationError
from pydantic import ValidationError

from beacon.api.deps import get_authenticator, get_settings
from beacon.auth import KeyAuthenticator
from beacon.config import Settings
from beacon.ingest.http import BodyTooLargeError, client_ip, read_body
from beacon.ingest.models import (
    EXAMPLE_REQUEST,
    MAX_BATCH,
    MAX_BODY_BYTES,
    IngestEnvelope,
    IngestResponse,
)
from beacon.ingest.service import IngestService
from beacon.keys import KeyKind
from beacon.metrics import INGESTED_EVENTS
from beacon.sites import normalize_origin

router = APIRouter(prefix="/v1", tags=["ingest"])

ACCEPTED_CONTENT_TYPES = frozenset({"application/json", "text/plain"})


def get_ingest_service(request: Request) -> IngestService:
    service: IngestService = request.app.state.ingest
    return service


def _request_body_doc() -> dict[str, Any]:
    body = {
        "schema": {"$ref": "#/components/schemas/IngestRequest"},
        "example": EXAMPLE_REQUEST,
    }
    return {"required": True, "content": {"text/plain": body, "application/json": body}}


@router.post(
    "/events",
    summary="Record events",
    description=(
        f"Accepts 1 to {MAX_BATCH} events. The body is JSON, sent as `text/plain` by the "
        "tracker (a CORS-safelisted type, so browsers send no preflight request) or as "
        "`application/json`. The write key goes in the body or the `key` query parameter, "
        "because `navigator.sendBeacon` cannot set headers.\n\n"
        "Events are validated one by one: invalid ones are listed in `rejected` and the "
        "rest are stored. Retrying with the same `event_id` and `ts` is safe. The response "
        "is `200` because the events are durably committed before it is sent."
    ),
    openapi_extra={"requestBody": _request_body_doc()},
    responses={
        400: {"description": "The body is not valid JSON."},
        401: {"description": "Missing or invalid write key."},
        403: {"description": "The Origin is not allowed for this site."},
        413: {"description": f"The body is larger than {MAX_BODY_BYTES // 1024} KB."},
        415: {"description": "Content-Type is not application/json or text/plain."},
        422: {"description": "The envelope is invalid (e.g. no events or too many)."},
    },
)
async def ingest_events(
    request: Request,
    authenticator: Annotated[KeyAuthenticator, Depends(get_authenticator)],
    service: Annotated[IngestService, Depends(get_ingest_service)],
    settings: Annotated[Settings, Depends(get_settings)],
    key: Annotated[str | None, Query(max_length=128, description="Write key.")] = None,
) -> IngestResponse:
    content_type = request.headers.get("content-type", "").split(";")[0].strip().lower()
    if content_type not in ACCEPTED_CONTENT_TYPES:
        raise HTTPException(
            status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, "Send application/json or text/plain."
        )
    try:
        body = await read_body(request, MAX_BODY_BYTES)
    except BodyTooLargeError:
        raise HTTPException(
            status.HTTP_413_CONTENT_TOO_LARGE, f"The body exceeds {MAX_BODY_BYTES} bytes."
        ) from None
    try:
        envelope = IngestEnvelope.model_validate_json(body)
    except ValidationError as exc:
        if any(error["type"] == "json_invalid" for error in exc.errors()):
            raise HTTPException(
                status.HTTP_400_BAD_REQUEST, "The body is not valid JSON."
            ) from None
        raise RequestValidationError(exc.errors(include_url=False)) from None

    plaintext = envelope.key or key
    principal = await authenticator.authenticate(plaintext, KeyKind.WRITE) if plaintext else None
    if principal is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "A valid write key is required.")

    # Abuse mitigation only: the write key is public (it is in every page's HTML), so the
    # Origin check stops other websites from casually sending events with it. Requests
    # without an Origin (servers, curl) are allowed; browsers always send one on a POST.
    origin = request.headers.get("origin")
    if origin is not None:
        try:
            allowed = normalize_origin(origin) in principal.allowed_origins
        except ValueError:
            allowed = False
        if not allowed:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "This origin is not allowed.")

    ip = client_ip(
        request.client.host if request.client else None,
        request.headers.get("x-forwarded-for"),
        settings.trusted_proxies,
    )
    result = await service.ingest(
        principal.site_id, envelope.events, ip, request.headers.get("user-agent", "")
    )
    INGESTED_EVENTS.labels("accepted").inc(result.accepted)
    INGESTED_EVENTS.labels("duplicate").inc(result.duplicates)
    INGESTED_EVENTS.labels("rejected").inc(len(result.rejected))
    INGESTED_EVENTS.labels("bot").inc(result.dropped_bots)
    return IngestResponse(
        accepted=result.accepted,
        duplicates=result.duplicates,
        rejected=result.rejected,
        dropped_bots=result.dropped_bots,
    )
