"""The events hypertable: 1-day chunks, columnstore after 7 days, dropped after 90 days.

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-01

Written by hand: autogenerate does not understand hypertables or their policies.
Verified against TimescaleDB 2.32.1, which uses the columnstore API names
(`enable_columnstore`, `add_columnstore_policy`) for what older versions called compression.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE events (
            ts            timestamptz NOT NULL,
            received_at   timestamptz NOT NULL DEFAULT now(),
            site_id       uuid        NOT NULL,
            event_id      uuid        NOT NULL,
            name          text        NOT NULL DEFAULT 'pageview',
            path          text        NOT NULL,
            referrer_host text,
            utm_source    text,
            utm_medium    text,
            utm_campaign  text,
            browser       text        NOT NULL,
            os            text        NOT NULL,
            device        text        NOT NULL,
            visitor_id    bigint      NOT NULL,
            CONSTRAINT ck_events_name   CHECK (name ~ '^[a-z0-9_.-]{1,64}$'),
            CONSTRAINT ck_events_path   CHECK (length(path) BETWEEN 1 AND 2048),
            CONSTRAINT ck_events_device CHECK (device IN ('desktop', 'mobile', 'tablet'))
        )
        """
    )
    # No default index on ts alone: every query filters by site, so (site_id, ts DESC)
    # serves them all and a second time index would only slow down ingest.
    op.execute(
        "SELECT create_hypertable('events', by_range('ts', INTERVAL '1 day'), "
        "create_default_indexes => false)"
    )
    op.execute(
        "CREATE UNIQUE INDEX uq_events_site_id_event_id_ts ON events (site_id, event_id, ts)"
    )
    op.execute("CREATE INDEX ix_events_site_id_ts ON events (site_id, ts DESC)")

    # Segmenting by site keeps each site's rows together in compressed batches, so a
    # one-site query decompresses only that site's segments.
    op.execute(
        "ALTER TABLE events SET (timescaledb.enable_columnstore, "
        "timescaledb.segmentby = 'site_id', timescaledb.orderby = 'ts DESC')"
    )
    op.execute("CALL add_columnstore_policy('events', after => INTERVAL '7 days')")
    op.execute("SELECT add_retention_policy('events', drop_after => INTERVAL '90 days')")


def downgrade() -> None:
    # Remove the jobs first so none of them can be running against the table as it is
    # dropped (dropping also removes chunks and any remaining jobs).
    op.execute("SELECT remove_retention_policy('events', if_exists => true)")
    op.execute("CALL remove_columnstore_policy('events', if_exists => true)")
    op.execute("DROP TABLE events")
