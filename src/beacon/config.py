"""Application settings, loaded from `BEACON_*` environment variables (or a `.env` file).

Invalid or inconsistent configuration fails at startup, never at the first request.
"""

from datetime import timedelta
from typing import Literal, Self

from pydantic import Field, IPvAnyNetwork, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from beacon.invariants import MIGRATION_POLICIES, invariant_violations


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="BEACON_",
        env_file=".env",
        extra="ignore",
        frozen=True,
    )

    # --- Database ---------------------------------------------------------------
    database_url: SecretStr = Field(
        description="SQLAlchemy URL using the asyncpg driver: postgresql+asyncpg://user:pw@host/db",
    )
    write_pool_size: int = Field(default=5, ge=1, le=100)
    read_pool_size: int = Field(default=5, ge=1, le=100)
    write_statement_timeout: timedelta = Field(default=timedelta(seconds=10), gt=timedelta(0))
    read_statement_timeout: timedelta = Field(default=timedelta(seconds=5), gt=timedelta(0))

    # --- Ingest -----------------------------------------------------------------
    ingest_window: timedelta = Field(
        default=timedelta(hours=72),
        description="Oldest event timestamp accepted, relative to now.",
    )
    future_tolerance: timedelta = Field(
        default=timedelta(minutes=5),
        description="Newest event timestamp accepted, relative to now (client clock skew).",
    )
    write_strategy: Literal["row_by_row", "executemany", "unnest", "copy"] = Field(
        default="unnest",  # chosen by benchmark: docs/adr/0004-write-strategy.md
        description="How event batches are written; see docs/adr and BENCHMARKS.md.",
    )
    trusted_proxies: list[IPvAnyNetwork] = Field(
        default_factory=list,
        description="Proxies whose X-Forwarded-For header is trusted. JSON list of CIDRs.",
    )

    # --- Read API ---------------------------------------------------------------
    read_cors_origins: list[str] = Field(default_factory=list)
    api_key_cache_ttl: timedelta = Field(default=timedelta(seconds=60), ge=timedelta(0))

    # --- Logging ----------------------------------------------------------------
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    log_format: Literal["json", "console"] = "json"

    @model_validator(mode="after")
    def _check_consistency(self) -> Self:
        url = self.database_url.get_secret_value()
        if not url.startswith("postgresql+asyncpg://"):
            raise ValueError("database_url must use the postgresql+asyncpg:// scheme")
        if not timedelta(0) < self.future_tolerance < self.ingest_window:
            raise ValueError("require 0 < future_tolerance < ingest_window")
        violations = invariant_violations(self.ingest_window, MIGRATION_POLICIES)
        if violations:
            raise ValueError("; ".join(violations))
        return self
