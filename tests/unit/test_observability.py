import json
import re
import uuid

import pytest

from beacon.app import create_app
from tests.helpers import app_client, make_settings


async def test_a_request_id_is_generated_echoed_or_replaced() -> None:
    async with app_client(make_settings()) as client:
        generated = await client.get("/livez")
        echoed = await client.get("/livez", headers={"x-request-id": "lb-trace.42"})
        replaced = await client.get("/livez", headers={"x-request-id": "bad id\n<script>"})
    assert re.fullmatch(r"[0-9a-f]{32}", generated.headers["x-request-id"])
    assert echoed.headers["x-request-id"] == "lb-trace.42"
    assert re.fullmatch(r"[0-9a-f]{32}", replaced.headers["x-request-id"])


async def test_errors_are_problem_documents_with_the_request_id() -> None:
    async with app_client(make_settings()) as client:
        response = await client.get("/no-such-page?key=bcn_w_secret")
    assert response.status_code == 404
    assert response.headers["content-type"] == "application/problem+json"
    body = response.json()
    assert body["title"] == "Not Found"
    assert body["status"] == 404
    assert body["instance"] == "/no-such-page"  # no query string: it may hold a key
    assert body["request_id"] == response.headers["x-request-id"]


async def test_validation_errors_list_problems_without_echoing_input() -> None:
    secret = "bcn_w_" + "s" * 200  # longer than allowed, so it fails validation
    async with app_client(make_settings()) as client:
        bad_param = await client.post(f"/v1/events?key={secret}", content=b"{}")
        bad_envelope = await client.post(
            "/v1/events", json={"events": [{}] * 501}, headers={"x-request-id": "r1"}
        )
        bad_path = await client.get("/v1/sites/not-a-uuid/stats/realtime")
    for response in (bad_param, bad_envelope, bad_path):
        assert response.status_code == 422
        assert response.headers["content-type"] == "application/problem+json"
        assert response.json()["errors"]
        assert "input" not in response.text
    assert secret not in bad_param.text


async def test_unhandled_errors_are_a_generic_500_and_logged_with_a_stack_trace(
    capsys: pytest.CaptureFixture[str],
) -> None:
    app = create_app(make_settings())

    @app.get("/boom")
    async def boom() -> None:
        raise RuntimeError("database password is hunter2")

    async with app_client(make_settings(), app) as client:
        response = await client.get("/boom")

    assert response.status_code == 500
    body = response.json()
    assert body["detail"] == "An unexpected error occurred."
    assert "hunter2" not in response.text
    assert body["request_id"] == response.headers["x-request-id"]
    logged = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    error = next(line for line in logged if line["event"] == "unhandled_error")
    assert error["request_id"] == body["request_id"]
    assert error["exception"][0]["exc_type"] == "RuntimeError"


async def test_access_log_has_route_status_and_request_id_but_no_query_or_ip(
    capsys: pytest.CaptureFixture[str],
) -> None:
    async with app_client(make_settings()) as client:
        capsys.readouterr()
        await client.get(f"/v1/sites/{uuid.uuid4()}/stats/realtime?key=bcn_r_secret")
    lines = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    access = next(line for line in lines if line["event"] == "request")
    assert access["route"] == "/v1/sites/{site_id}/stats/realtime"
    assert access["status"] == 401
    assert access["request_id"]
    assert "secret" not in json.dumps(access)
    assert "127.0.0.1" not in json.dumps(lines)


async def test_metrics_use_route_templates_not_raw_paths() -> None:
    site = uuid.uuid4()
    async with app_client(make_settings()) as client:
        await client.get("/livez")
        await client.get(f"/v1/sites/{site}/stats/realtime")
        await client.post("/v1/events", content=b"{nope", headers={"content-type": "text/plain"})
        metrics = (await client.get("/metrics")).text
    assert 'beacon_http_requests_total{method="GET",route="/livez",status="200"}' in metrics
    assert 'route="/v1/sites/{site_id}/stats/realtime",status="401"' in metrics
    assert str(site) not in metrics
    assert "beacon_http_request_duration_seconds_bucket" in metrics
    assert "beacon_ingest_events_total" in metrics


async def test_tracker_is_served_with_caching_headers() -> None:
    async with app_client(make_settings()) as client:
        first = await client.get("/beacon.js")
        again = await client.get("/beacon.js", headers={"if-none-match": first.headers["etag"]})
    assert first.status_code == 200
    assert first.headers["content-type"].startswith("text/javascript")
    assert first.headers["cache-control"] == "public, max-age=3600"
    assert "sendBeacon" in first.text
    assert again.status_code == 304
    assert again.content == b""


async def test_openapi_docs_are_served() -> None:
    async with app_client(make_settings()) as client:
        docs = await client.get("/docs")
        schema = await client.get("/openapi.json")
    assert docs.status_code == 200
    assert "/v1/sites/{site_id}/stats/timeseries" in schema.json()["paths"]
