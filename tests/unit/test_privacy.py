import uuid
from datetime import UTC, date, datetime, timedelta

from hypothesis import given
from hypothesis import strategies as st

from beacon.privacy import oldest_needed_day, visitor_id

SALT_MONDAY = b"m" * 32
SALT_TUESDAY = b"t" * 32
SITE_A = uuid.UUID(int=1)
SITE_B = uuid.UUID(int=2)
UA = "Mozilla/5.0 Firefox/132.0"


def test_same_visitor_same_day_same_site_gets_the_same_id() -> None:
    assert visitor_id(SALT_MONDAY, SITE_A, "203.0.113.9", UA) == visitor_id(
        SALT_MONDAY, SITE_A, "203.0.113.9", UA
    )


def test_ids_differ_across_days_sites_ips_and_browsers() -> None:
    base = visitor_id(SALT_MONDAY, SITE_A, "203.0.113.9", UA)
    assert visitor_id(SALT_TUESDAY, SITE_A, "203.0.113.9", UA) != base
    assert visitor_id(SALT_MONDAY, SITE_B, "203.0.113.9", UA) != base
    assert visitor_id(SALT_MONDAY, SITE_A, "203.0.113.10", UA) != base
    assert visitor_id(SALT_MONDAY, SITE_A, "203.0.113.9", UA + " ") != base


def test_ipv4_and_its_ipv6_mapped_form_are_the_same_visitor() -> None:
    assert visitor_id(SALT_MONDAY, SITE_A, "203.0.113.9", UA) == visitor_id(
        SALT_MONDAY, SITE_A, "::ffff:203.0.113.9", UA
    )


@given(st.binary(min_size=32, max_size=32), st.uuids(), st.ip_addresses(), st.text(max_size=100))
def test_ids_always_fit_a_postgres_bigint(
    salt: bytes, site: uuid.UUID, ip: object, user_agent: str
) -> None:
    assert -(2**63) <= visitor_id(salt, site, str(ip), user_agent) < 2**63


def test_salts_are_needed_only_while_their_day_can_still_receive_events() -> None:
    window = timedelta(hours=72)
    # Thursday 10:00: the oldest acceptable event is Monday 10:00, so Monday is needed.
    now = datetime(2026, 12, 3, 10, 0, tzinfo=UTC)
    assert oldest_needed_day(now, window) == date(2026, 11, 30)
    # Just after midnight Friday, Monday 00:00-23:59 is still partly inside the window
    # until Friday 00:00 + ... -> on Friday 00:00:01 the oldest event is Tue 00:00:01.
    assert oldest_needed_day(datetime(2026, 12, 4, 0, 0, 1, tzinfo=UTC), window) == date(
        2026, 12, 1
    )
