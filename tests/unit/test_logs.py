import json
import logging

import pytest
import structlog

from beacon.logs import configure_logging


def test_json_logs_are_one_object_per_line_including_stdlib_loggers(
    capsys: pytest.CaptureFixture[str],
) -> None:
    configure_logging("INFO", "json")

    structlog.get_logger("beacon.test").info("hello", answer=42)
    logging.getLogger("uvicorn.error").warning("from stdlib")

    lines = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    assert lines[0]["event"] == "hello"
    assert lines[0]["answer"] == 42
    assert lines[0]["level"] == "info"
    assert "timestamp" in lines[0]
    assert lines[1]["event"] == "from stdlib"
    assert lines[1]["logger"] == "uvicorn.error"


def test_uvicorn_access_log_is_disabled_because_it_contains_client_ips(
    capsys: pytest.CaptureFixture[str],
) -> None:
    configure_logging("INFO", "json")
    logging.getLogger("uvicorn.access").info("203.0.113.9 - GET /")
    assert capsys.readouterr().out == ""


def test_bound_context_appears_on_every_line(capsys: pytest.CaptureFixture[str]) -> None:
    configure_logging("INFO", "console")
    with structlog.contextvars.bound_contextvars(request_id="abc123"):
        structlog.get_logger("beacon.test").info("handled")
    assert "request_id=abc123" in capsys.readouterr().out
