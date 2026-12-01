# syntax=docker/dockerfile:1

# The builder and runtime stages must use the same base image: the virtualenv's python
# symlink points at the base image's interpreter.
ARG PYTHON_IMAGE=python:3.13.13-slim-trixie

# ---------------------------------------------------------------------------
# Builder: resolve and install dependencies with uv.
# ---------------------------------------------------------------------------
FROM ${PYTHON_IMAGE} AS builder

COPY --from=ghcr.io/astral-sh/uv:0.12.7 /uv /bin/uv

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=0 \
    UV_PROJECT_ENVIRONMENT=/app/.venv

WORKDIR /app

# 1) Dependencies only. This layer is rebuilt only when the lockfile changes, so ordinary
#    code changes reuse it.
RUN --mount=type=cache,target=/root/.cache/uv \
    --mount=type=bind,source=uv.lock,target=uv.lock \
    --mount=type=bind,source=pyproject.toml,target=pyproject.toml \
    uv sync --frozen --no-dev --no-install-project

# 2) The project itself, installed non-editable so the runtime image doesn't need src/.
COPY pyproject.toml uv.lock README.md ./
COPY src ./src
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --no-editable

# ---------------------------------------------------------------------------
# Runtime: only the interpreter, the virtualenv and an unprivileged user.
# ---------------------------------------------------------------------------
FROM ${PYTHON_IMAGE} AS runtime

RUN groupadd --system beacon && useradd --system --gid beacon --no-create-home beacon

WORKDIR /app
COPY --from=builder /app/.venv /app/.venv
# Lets the same image run `alembic upgrade head` (the compose `migrate` service).
COPY alembic.ini ./

ENV PATH="/app/.venv/bin:${PATH}" \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1

USER beacon
EXPOSE 8000

# No curl in a slim image, so probe with the interpreter that is already there.
HEALTHCHECK --interval=10s --timeout=3s --start-period=10s --retries=3 \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/livez', timeout=2)"]

# One process per container: scale by running more containers, not more workers.
# --no-proxy-headers: Beacon resolves the client IP itself, trusting X-Forwarded-For only
# from configured proxies. --no-access-log: uvicorn's access log contains client IPs.
CMD ["uvicorn", "beacon.app:create_app", "--factory", \
     "--host", "0.0.0.0", "--port", "8000", \
     "--no-proxy-headers", "--no-access-log"]
