import ipaddress

import pytest

from beacon.ingest.http import client_ip

PROXIES = [ipaddress.ip_network("10.0.0.0/8")]


@pytest.mark.parametrize(
    ("peer", "forwarded_for", "trusted", "expected"),
    [
        # No proxies configured: the header is ignored, whatever it claims.
        ("203.0.113.9", "198.51.100.1", [], "203.0.113.9"),
        # The peer is not one of our proxies: a client cannot spoof its IP with the header.
        ("203.0.113.9", "198.51.100.1", PROXIES, "203.0.113.9"),
        # Our proxy appended the real client.
        ("10.0.0.2", "198.51.100.1", PROXIES, "198.51.100.1"),
        # Client-supplied junk on the left is skipped: the rightmost untrusted hop wins.
        ("10.0.0.2", "1.2.3.4, 198.51.100.1, 10.0.0.3", PROXIES, "198.51.100.1"),
        # Everything is a proxy: fall back to the socket.
        ("10.0.0.2", "10.0.0.5", PROXIES, "10.0.0.2"),
        # Malformed chain: fall back to the socket.
        ("10.0.0.2", "not-an-ip", PROXIES, "10.0.0.2"),
        ("10.0.0.2", None, PROXIES, "10.0.0.2"),
        (None, None, PROXIES, "0.0.0.0"),
    ],
)
def test_client_ip(
    peer: str | None,
    forwarded_for: str | None,
    trusted: list[ipaddress.IPv4Network],
    expected: str,
) -> None:
    assert client_ip(peer, forwarded_for, trusted) == expected
