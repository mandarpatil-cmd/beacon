"""HTTP-level helpers for ingest: bounded body reading and client IP resolution."""

import ipaddress
from collections.abc import Sequence

from starlette.requests import Request

type Network = ipaddress.IPv4Network | ipaddress.IPv6Network


class BodyTooLargeError(Exception):
    pass


async def read_body(request: Request, limit: int) -> bytes:
    """Read at most `limit` bytes. Content-Length is checked first (cheap rejection), but it
    is not trusted: it can be missing (chunked) or wrong, so the stream is counted too."""
    declared = request.headers.get("content-length", "")
    if declared.isdigit() and int(declared) > limit:
        raise BodyTooLargeError
    body = bytearray()
    async for chunk in request.stream():
        body += chunk
        if len(body) > limit:
            raise BodyTooLargeError
    return bytes(body)


def _is_trusted(ip: str, trusted: Sequence[Network]) -> bool:
    try:
        address = ipaddress.ip_address(ip)
    except ValueError:
        return False
    return any(address in network for network in trusted)


def client_ip(peer: str | None, forwarded_for: str | None, trusted: Sequence[Network]) -> str:
    """The visitor's IP. X-Forwarded-For is honoured only when the direct peer is a
    configured proxy; otherwise any client could claim any IP and inflate visitor counts.

    With a trusted peer, walk X-Forwarded-For from the right (the hops our proxies
    appended) and return the first address that is not one of our proxies.
    """
    if peer is None:
        return "0.0.0.0"  # noqa: S104 - not a bind address; only reachable without a socket
    if not forwarded_for or not _is_trusted(peer, trusted):
        return peer
    for hop in reversed([hop.strip() for hop in forwarded_for.split(",")]):
        try:
            address = str(ipaddress.ip_address(hop))
        except ValueError:
            return peer  # a malformed chain is not evidence of anything: use the socket
        if not _is_trusted(address, trusted):
            return address
    return peer
