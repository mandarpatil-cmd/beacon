"""Continuous aggregates: hourly/daily totals and one daily aggregate per breakdown dimension.

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-01

* Buckets are in UTC (the server session time zone is UTC).
* `count(DISTINCT visitor_id)` is supported inside continuous aggregates on 2.32.1
  (verified), so visitor counts are exact per bucket and per value.
* Distinct counts are not additive: hourly visitors cannot be summed into daily visitors,
  and visitors per path cannot be derived from a table grouped by every dimension. That
  is why there is a separate daily aggregate (not one built from the hourly one) and one
  aggregate per dimension.
* `materialized_only = false` turns on real-time aggregation explicitly. On this version
  the default is `true` (verified), which would hide everything newer than the last refresh.
* Created WITH NO DATA because materialising data cannot happen inside a transaction;
  the refresh policies fill them in.
* Refresh window: start_offset 4 days > 72 h ingest window, so late events are always
  re-materialised. Aggregates are kept for 2 years.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Frozen copy (not imported from beacon.schema): this migration must never change.
DIMENSIONS = ("path", "referrer_host", "utm_source", "browser", "os", "device")


def _create(view: str, select: str, schedule: str) -> None:
    op.execute(
        f"""
        CREATE MATERIALIZED VIEW {view}
        WITH (timescaledb.continuous, timescaledb.materialized_only = false) AS
        {select}
        WITH NO DATA
        """
    )
    op.execute(
        f"SELECT add_continuous_aggregate_policy('{view}', "
        f"start_offset => INTERVAL '4 days', end_offset => INTERVAL '1 hour', "
        f"schedule_interval => INTERVAL '{schedule}')"
    )
    op.execute(f"SELECT add_retention_policy('{view}', drop_after => INTERVAL '730 days')")


def _totals(bucket: str) -> str:
    return f"""
        SELECT site_id, name, time_bucket(INTERVAL '{bucket}', ts) AS bucket,
               count(*) AS events, count(DISTINCT visitor_id) AS visitors
        FROM events
        GROUP BY site_id, name, bucket
    """


def upgrade() -> None:
    _create("stats_hourly", _totals("1 hour"), schedule="15 minutes")
    _create("stats_daily", _totals("1 day"), schedule="1 hour")
    for dimension in DIMENSIONS:
        _create(
            f"stats_daily_{dimension}",
            f"""
            SELECT site_id, time_bucket(INTERVAL '1 day', ts) AS day, {dimension} AS value,
                   count(*) AS pageviews, count(DISTINCT visitor_id) AS visitors
            FROM events
            WHERE name = 'pageview'
            GROUP BY site_id, day, value
            """,
            schedule="1 hour",
        )


# Dropping a view while its refresh job is running fails with "tuple concurrently deleted"
# (seen in the round-trip test on CI). Retry briefly, for that error only, until the
# in-flight refresh finishes; anything else, or a refresh that never ends, still raises.
_DROP_WITH_RETRY = """
DO $$
BEGIN
    FOR attempt IN 1..50 LOOP
        BEGIN
            DROP MATERIALIZED VIEW {view};
            RETURN;
        EXCEPTION WHEN internal_error THEN
            IF SQLERRM <> 'tuple concurrently deleted' OR attempt = 50 THEN
                RAISE;
            END IF;
            PERFORM pg_sleep(0.2);
        END;
    END LOOP;
END
$$
"""


def downgrade() -> None:
    views = [f"stats_daily_{d}" for d in reversed(DIMENSIONS)] + ["stats_daily", "stats_hourly"]
    # The scheduler starts refresh jobs as soon as their policies exist. Remove the policies
    # in committed transactions first: removed inside this migration's transaction they stay
    # visible to the scheduler, which can keep starting refreshes until we commit.
    with op.get_context().autocommit_block():
        for view in views:
            op.execute(f"SELECT remove_retention_policy('{view}', if_exists => true)")
            op.execute(f"SELECT remove_continuous_aggregate_policy('{view}', if_exists => true)")
    # A refresh that started before its policy was removed may still be running.
    for view in views:
        op.execute(_DROP_WITH_RETRY.format(view=view))
