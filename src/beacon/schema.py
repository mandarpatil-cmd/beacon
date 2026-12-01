"""SQLAlchemy Core table definitions.

`metadata` describes the plain tables plus the `events` hypertable's columns and indexes.
Alembic's autogenerate uses it only as a cross-check (a test asserts it matches the
hand-written migrations). The migrations are the source of truth for the schema, because
autogenerate does not understand hypertables, columnstore settings, policies or
continuous aggregates.

`views` describes the continuous aggregates so queries can be built with Core. It is
kept out of `metadata` so autogenerate never tries to create them as tables.
"""

from sqlalchemy import (
    ARRAY,
    BigInteger,
    CheckConstraint,
    Column,
    Date,
    DateTime,
    ForeignKey,
    Index,
    LargeBinary,
    MetaData,
    Table,
    Text,
    Uuid,
    func,
    text,
)

metadata = MetaData(
    naming_convention={
        "pk": "pk_%(table_name)s",
        "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
        "uq": "uq_%(table_name)s_%(column_0_N_name)s",
        "ix": "ix_%(table_name)s_%(column_0_N_name)s",
        "ck": "ck_%(table_name)s_%(constraint_name)s",
    }
)


def _created_at() -> Column[object]:
    return Column("created_at", DateTime(timezone=True), nullable=False, server_default=func.now())


sites = Table(
    "sites",
    metadata,
    Column("id", Uuid, primary_key=True, server_default=text("gen_random_uuid()")),
    Column("name", Text, nullable=False),
    Column("domain", Text, nullable=False, unique=True),
    Column("allowed_origins", ARRAY(Text), nullable=False, server_default=text("'{}'")),
    _created_at(),
)

api_keys = Table(
    "api_keys",
    metadata,
    Column("id", Uuid, primary_key=True, server_default=text("gen_random_uuid()")),
    Column("site_id", Uuid, ForeignKey("sites.id", ondelete="CASCADE"), nullable=False, index=True),
    Column("kind", Text, nullable=False),
    Column("prefix", Text, nullable=False, unique=True),
    Column("key_hash", LargeBinary, nullable=False),
    _created_at(),
    Column("revoked_at", DateTime(timezone=True), nullable=True),
    CheckConstraint("kind IN ('write', 'read')", name="kind"),
)

visitor_salts = Table(
    "visitor_salts",
    metadata,
    Column("day", Date, primary_key=True),
    Column("salt", LargeBinary, nullable=False),
    _created_at(),
)

events = Table(
    "events",
    metadata,
    Column("ts", DateTime(timezone=True), nullable=False),
    Column("received_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
    Column("site_id", Uuid, nullable=False),
    Column("event_id", Uuid, nullable=False),
    Column("name", Text, nullable=False, server_default=text("'pageview'")),
    Column("path", Text, nullable=False),
    Column("referrer_host", Text),
    Column("utm_source", Text),
    Column("utm_medium", Text),
    Column("utm_campaign", Text),
    Column("browser", Text, nullable=False),
    Column("os", Text, nullable=False),
    Column("device", Text, nullable=False),
    Column("visitor_id", BigInteger, nullable=False),
    # Idempotency. A unique index on a hypertable must include the partitioning column (ts).
    Index("uq_events_site_id_event_id_ts", "site_id", "event_id", "ts", unique=True),
    # Every read is "one site, a time range".
    Index("ix_events_site_id_ts", "site_id", text("ts DESC")),
)

# ---------------------------------------------------------------------------
# Continuous aggregates (read-only views, created by migration 0003).
# ---------------------------------------------------------------------------
views = MetaData()

BREAKDOWN_DIMENSIONS = ("path", "referrer_host", "utm_source", "browser", "os", "device")
"""Each has a daily aggregate `stats_daily_<dimension>` with a uniform `value` column."""


def _stats_view(name: str, bucket: str) -> Table:
    return Table(
        name,
        views,
        Column("site_id", Uuid),
        Column("name", Text),
        Column(bucket, DateTime(timezone=True)),
        Column("events", BigInteger),
        Column("visitors", BigInteger),
    )


stats_hourly = _stats_view("stats_hourly", "bucket")
stats_daily = _stats_view("stats_daily", "bucket")

breakdown_views: dict[str, Table] = {
    dimension: Table(
        f"stats_daily_{dimension}",
        views,
        Column("site_id", Uuid),
        Column("day", DateTime(timezone=True)),
        Column("value", Text),
        Column("pageviews", BigInteger),
        Column("visitors", BigInteger),
    )
    for dimension in BREAKDOWN_DIMENSIONS
}
