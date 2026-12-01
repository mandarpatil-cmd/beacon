# Contributing

## Setup

```bash
uv sync                       # Python 3.13.13 (pinned in .python-version) + locked dependencies
uv run pre-commit install     # ruff, ruff format and mypy on every commit
cp .env.example .env          # only needed to run the API or CLI on the host
docker compose up -d db       # a local TimescaleDB on localhost:5433
uv run alembic upgrade head
uv run uvicorn beacon.app:create_app --factory --reload
```

## Checks (identical locally and in CI)

| Command | What it runs |
|---|---|
| `uv run poe lint` / `fmt` / `fmt-check` | ruff |
| `uv run poe typecheck` | mypy in strict mode (with the pydantic plugin) over `src`, `tests`, `bench` |
| `uv run poe test` | pytest with branch coverage; fails under 90 % |
| `uv run poe test-js` | the tracker's Node tests (`tests/js`) |
| `uv run poe check` | all of the above |
| `uv run poe audit` | pip-audit on the exported lockfile |
| `cd web && npm run check` | dashboard: oxlint, `tsc --noEmit`, vitest, production build |

Integration tests (`tests/integration`) start one TimescaleDB container per session with
testcontainers, apply the migrations once, and keep tests isolated by giving each test its
own site (or its own database when a test changes the schema). Run
`uv run pytest -m "not integration"` for a quick loop without Docker.

## Conventions

* **Migrations are written by hand** and never edited after they have run anywhere: add a
  new revision instead. Every migration needs a working `downgrade()`, which is tested by
  the round-trip test. If you change `beacon/schema.py`, the autogenerate-diff test tells
  you whether the migrations still match.
* **Time windows** (ingest, refresh, compression, retention) must keep their ordering; see
  `src/beacon/invariants.py` and `docs/architecture.md`.
* **No numbers by hand.** Performance claims go through `bench/`, `bench/results/` and
  `uv run python -m bench.report`.
* **Never log or store a raw IP or an API key.** Tests check the access log and stored rows.
* Commits follow [Conventional Commits](https://www.conventionalcommits.org/).
* Significant design decisions get an ADR in `docs/adr/` (context, decision, alternatives,
  consequences).
