"""The CLI end to end against a real database.

These are sync tests on purpose: the CLI calls asyncio.run(), which cannot run inside the
event loop that async tests use.
"""

import re
import uuid

import pytest
from typer.testing import CliRunner

from beacon.cli import app


@pytest.fixture
def cli(migrated_url: str, monkeypatch: pytest.MonkeyPatch) -> CliRunner:
    monkeypatch.setenv("BEACON_DATABASE_URL", migrated_url)
    return CliRunner()


def test_site_and_key_lifecycle(cli: CliRunner) -> None:
    domain = f"cli{uuid.uuid4().hex[:8]}.example"

    created = cli.invoke(
        app, ["site", "create", "CLI site", domain, "--origin", "http://localhost:8080"]
    )
    assert created.exit_code == 0, created.output
    site_id = re.search(r"id:\s+(\S+)", created.output)
    assert site_id is not None
    assert "http://localhost:8080" in created.output

    listed = cli.invoke(app, ["site", "list"])
    assert domain in listed.output

    key = cli.invoke(app, ["key", "create", site_id[1], "--kind", "read"])
    assert key.exit_code == 0, key.output
    assert re.search(r"bcn_r_[A-Za-z0-9_-]{43}", key.output)

    keys = cli.invoke(app, ["key", "list", site_id[1]])
    prefix = re.search(r"(bcn_r_\S{12})…\s+read\s+created \S+\s+active", keys.output)
    assert prefix is not None, keys.output

    assert cli.invoke(app, ["key", "revoke", prefix[1]]).exit_code == 0
    assert "revoked" in cli.invoke(app, ["key", "list", site_id[1]]).output
    assert cli.invoke(app, ["key", "revoke", prefix[1]]).exit_code == 1


def test_duplicate_domains_are_refused(cli: CliRunner) -> None:
    domain = f"dup{uuid.uuid4().hex[:8]}.example"
    assert cli.invoke(app, ["site", "create", "A", domain]).exit_code == 0
    duplicate = cli.invoke(app, ["site", "create", "B", domain])
    assert duplicate.exit_code == 1
    assert "already exists" in duplicate.output


def test_invalid_input_is_refused_with_a_message(cli: CliRunner) -> None:
    bad_origin = cli.invoke(app, ["site", "create", "A", "x.example", "--origin", "example.com"])
    assert bad_origin.exit_code == 1
    assert "origin" in bad_origin.output

    missing_site = cli.invoke(app, ["key", "create", str(uuid.uuid4()), "--kind", "write"])
    assert missing_site.exit_code == 1
    assert "No site" in missing_site.output
