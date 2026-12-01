"""The time-window invariants that keep late events and aggregates correct.

    ingest window  <  aggregate refresh window  <  compress after  <  raw retention
       (72 h)              (4 days)                  (7 days)          (90 days)

Each `<` protects a specific failure mode:

* ingest < refresh:   an event that arrives late is still inside the window the
                      continuous-aggregate refresh policy recomputes, so it is counted.
* refresh < compress: late events only ever land in uncompressed chunks, and the refresh
                      never has to read freshly compressed data it is still changing.
* compress < retention: chunks are compressed long before they are dropped, and nothing
                      inside the refresh window is ever dropped, so aggregates never lose rows.

The migrations hardcode the database-side durations (a migration must never change once
written). `MIGRATION_POLICIES` mirrors them so settings can be validated at startup, and
`/readyz` re-checks the *real* policies read from `timescaledb_information`, so drift
between this file and the database is caught rather than assumed away.
"""

from dataclasses import dataclass
from datetime import timedelta
from itertools import pairwise


@dataclass(frozen=True, slots=True)
class StoragePolicies:
    """Database-side retention and aggregation durations."""

    refresh_window: timedelta
    """How far back the continuous-aggregate refresh policies recompute (start_offset)."""
    compress_after: timedelta
    raw_retention: timedelta


MIGRATION_POLICIES = StoragePolicies(
    refresh_window=timedelta(days=4),
    compress_after=timedelta(days=7),
    raw_retention=timedelta(days=90),
)
"""The values the migrations create. Keep in sync with `beacon/migrations/versions`."""


def invariant_violations(ingest_window: timedelta, policies: StoragePolicies) -> list[str]:
    """Return a human-readable description of every broken invariant (empty if all hold)."""
    chain = [
        ("ingest window", ingest_window),
        ("aggregate refresh window", policies.refresh_window),
        ("compress after", policies.compress_after),
        ("raw retention", policies.raw_retention),
    ]
    return [
        f"{left_name} ({left}) must be shorter than {right_name} ({right})"
        for (left_name, left), (right_name, right) in pairwise(chain)
        if not left < right
    ]
