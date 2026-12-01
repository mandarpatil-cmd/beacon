from datetime import timedelta

import pytest
from pydantic import ValidationError

from tests.helpers import make_settings


def test_defaults_are_valid() -> None:
    settings = make_settings()
    assert settings.ingest_window == timedelta(hours=72)
    assert settings.read_statement_timeout < settings.write_statement_timeout


def test_database_password_is_not_exposed_in_repr() -> None:
    settings = make_settings("postgresql+asyncpg://u:hunter2@db/beacon")
    assert "hunter2" not in repr(settings)


def test_rejects_a_non_asyncpg_url() -> None:
    with pytest.raises(ValidationError, match="asyncpg"):
        make_settings("postgresql://u:p@db/beacon")


def test_rejects_an_ingest_window_that_breaks_the_invariants() -> None:
    with pytest.raises(ValidationError, match="ingest window"):
        make_settings(ingest_window=timedelta(days=5))


@pytest.mark.parametrize("tolerance", [timedelta(0), timedelta(hours=100)])
def test_rejects_a_future_tolerance_outside_the_ingest_window(tolerance: timedelta) -> None:
    with pytest.raises(ValidationError, match="future_tolerance"):
        make_settings(future_tolerance=tolerance)


def test_reads_settings_from_prefixed_environment_variables(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("BEACON_INGEST_WINDOW", "PT48H")
    monkeypatch.setenv("BEACON_TRUSTED_PROXIES", '["10.0.0.0/8"]')
    settings = make_settings()
    assert settings.ingest_window == timedelta(hours=48)
    assert [str(net) for net in settings.trusted_proxies] == ["10.0.0.0/8"]
