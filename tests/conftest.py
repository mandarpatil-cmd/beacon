from collections.abc import Iterator
from pathlib import Path

import pytest
from testcontainers.community.postgres import PostgresContainer

from tests.helpers import TIMESCALE_IMAGE

INTEGRATION_DIR = Path(__file__).parent / "integration"


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    """Everything under tests/integration needs Docker; `-m "not integration"` skips it."""
    for item in items:
        if INTEGRATION_DIR in item.path.parents:
            item.add_marker(pytest.mark.integration)


@pytest.fixture(scope="session")
def database_url() -> Iterator[str]:
    """One TimescaleDB container for the whole test session."""
    with PostgresContainer(
        TIMESCALE_IMAGE, username="beacon", password="beacon", dbname="beacon", driver=None
    ) as container:
        url = container.get_connection_url()
        yield url.replace("postgresql://", "postgresql+asyncpg://", 1)
