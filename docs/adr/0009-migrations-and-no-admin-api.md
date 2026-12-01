# 9. Hand-written Alembic migrations run as a separate step; no admin HTTP API

- Status: accepted
- Code: `src/beacon/migrations/`, `compose.yaml` (`migrate` service), `src/beacon/cli.py`

## Migrations

* **Alembic owns the whole schema, including every TimescaleDB object.** Migrations are
  written by hand with `op.execute`: autogenerate does not understand hypertables,
  columnstore settings, policies or continuous aggregates. A test still runs
  autogenerate's comparison against `beacon.schema.metadata` and expects no differences,
  so the Core table definitions used by queries cannot drift from the migrations.
* **Durations are hardcoded in migrations** (they must never change once run anywhere).
  `beacon.invariants.MIGRATION_POLICIES` mirrors them for settings validation, and a test
  reads the live policies back to catch drift.
* **Every migration has a working downgrade**, tested as upgrade → downgrade to base →
  upgrade on a fresh database. That test caught a real race: TimescaleDB starts refresh
  jobs immediately, and dropping a view while its refresh ran failed with "tuple
  concurrently deleted". Downgrades now remove policy jobs before dropping objects.
* **Migrations run in a one-off `migrate` container** before the API starts
  (`depends_on: condition: service_completed_successfully`). The API never changes the
  schema at startup: with several replicas, startup migrations race each other, and a
  failed migration would crash-loop the API instead of failing one visible job.
  `/readyz` reports "not ready" until the schema is at head.

## No admin HTTP API

Sites and keys are managed with the `beacon` CLI (`docker compose exec api beacon …`).
Anyone who can run it already has database credentials, so it adds no attack surface. An
admin API would need its own authentication, authorisation, rate limiting and audit
logging, which is a lot of security-sensitive code for operations that happen a few times
a year.
