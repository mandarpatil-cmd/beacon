from datetime import timedelta

from beacon.invariants import MIGRATION_POLICIES, StoragePolicies, invariant_violations


def test_default_configuration_satisfies_every_invariant() -> None:
    assert invariant_violations(timedelta(hours=72), MIGRATION_POLICIES) == []


def test_ingest_window_reaching_the_refresh_window_is_a_violation() -> None:
    violations = invariant_violations(timedelta(days=4), MIGRATION_POLICIES)
    assert len(violations) == 1
    assert "ingest window" in violations[0]


def test_every_broken_link_in_the_chain_is_reported() -> None:
    inverted = StoragePolicies(
        refresh_window=timedelta(days=10),
        compress_after=timedelta(days=7),
        raw_retention=timedelta(days=5),
    )
    violations = invariant_violations(timedelta(hours=72), inverted)
    assert len(violations) == 2
    assert "compress after" in violations[0]
    assert "raw retention" in violations[1]
