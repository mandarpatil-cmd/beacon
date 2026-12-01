"""Structured logging.

Everything, including third-party stdlib loggers such as uvicorn's, goes through
structlog so each line is one JSON object with the same fields. Context bound with
`structlog.contextvars` (for example the request ID) appears on every line.
"""

import logging
import os
import sys
from typing import Literal

import structlog
from structlog.typing import Processor


def configure_logging(level: str = "INFO", fmt: Literal["json", "console"] = "json") -> None:
    shared: list[Processor] = [
        structlog.contextvars.merge_contextvars,
        structlog.stdlib.add_log_level,
        structlog.stdlib.add_logger_name,
        structlog.processors.TimeStamper(fmt="iso", utc=True),
    ]
    if fmt == "json":
        renderer: list[Processor] = [
            structlog.processors.dict_tracebacks,
            structlog.processors.JSONRenderer(),
        ]
    else:
        # structlog colours by platform, not by destination (always on Linux), which puts
        # ANSI escapes into piped or captured output. Colour only a real terminal, and
        # honour NO_COLOR (https://no-color.org).
        colors = sys.stdout.isatty() and not os.environ.get("NO_COLOR")
        renderer = [structlog.dev.ConsoleRenderer(colors=colors)]

    structlog.configure(
        processors=[*shared, structlog.stdlib.ProcessorFormatter.wrap_for_formatter],
        logger_factory=structlog.stdlib.LoggerFactory(),
        wrapper_class=structlog.stdlib.BoundLogger,
        cache_logger_on_first_use=False,
    )

    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(
        structlog.stdlib.ProcessorFormatter(
            foreign_pre_chain=shared,
            processors=[structlog.stdlib.ProcessorFormatter.remove_processors_meta, *renderer],
        )
    )
    root = logging.getLogger()
    root.handlers = [handler]
    root.setLevel(level)

    # Uvicorn installs its own handlers; route its logs through ours instead.
    for name in ("uvicorn", "uvicorn.error"):
        logging.getLogger(name).handlers = []
        logging.getLogger(name).propagate = True
    # Uvicorn's access log prints the client IP, which Beacon never logs.
    # Beacon writes its own access log line (without the IP) in middleware.
    logging.getLogger("uvicorn.access").disabled = True
