# 8. Fully async stack, separate read/write pools, one process per container

- Status: accepted
- Code: `src/beacon/db.py`, `src/beacon/api/stats.py` (`read_connection`), `Dockerfile`

## Decision

* **Async end to end:** FastAPI, SQLAlchemy 2.0 asyncio with **asyncpg** (it works with
  Windows' default Proactor event loop; psycopg's async mode does not). SQLAlchemy **Core**,
  not the ORM: analytics is set-based SQL, so an identity map and unit of work add
  overhead without value.
* **Two engines (pools)** on the same database:
  * write pool (ingest, key lookups): `statement_timeout` 10 s;
  * read pool (stats, export): `statement_timeout` 5 s.

  A slow dashboard query can never take the connections ingest needs, and runaway reads
  are cut off by the server itself. `max_overflow = 0` makes the pool size a hard limit.
* **Connection math.** In compose, `timescaledb-tune` sizes `max_connections` to the 2 GB
  container: **25** (measured, not the usual 100). Each API replica uses at most
  `write (5) + read (5) = 10`, so two replicas (20) still leave room for the migrate job,
  a CLI session and Postgres's 3 superuser-reserved slots. More replicas need a larger
  `max_connections` or a pooler such as PgBouncer.
* **One uvicorn process per container.** Scale by running more containers. Each process
  then owns its Prometheus registry (no multiprocess mode), its caches (salts, keys) and
  its pool, so the connection math above is per container.
* **Connections are taken only after authentication**: FastAPI resolves every dependency
  even when another fails validation, so the read connection depends on the auth
  dependency. Found by a test: an invalid request had been taking a pool connection.
* **Shutdown** disposes both engines in the lifespan handler.

## Alternatives

* **Sync SQLAlchemy in a threadpool:** simpler mental model, but a thread per in-flight
  query and no cheap way to hold many slow clients.
* **gunicorn with several uvicorn workers:** the usual setup, but it multiplies pools and
  caches inside one container and needs Prometheus multiprocess mode. Containers are the
  unit of scaling here.

## Consequences

* The HTTP benchmark's latency at 32 concurrent clients is mostly queueing for one CPU
  (Little's law: 32 / 381 req/s ≈ 84 ms, close to the measured 80 ms median). This is
  inferred from the numbers, not measured with a profiler. Throughput per replica is
  bounded by Python CPU, not by the database.
