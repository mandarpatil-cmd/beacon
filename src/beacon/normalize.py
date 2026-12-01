"""Turning raw URLs from the tracker into the values Beacon stores.

The goal is low-cardinality, privacy-preserving values:
* `path` drops the query string and fragment, which often carry tokens or personal data;
* `referrer_host` keeps only the host, never the full referring URL;
* campaign parameters (utm_*) are the only part of the query string that is kept.
"""

from dataclasses import dataclass
from urllib.parse import parse_qs, urlsplit

MAX_PATH_LENGTH = 2048
MAX_UTM_LENGTH = 256


@dataclass(frozen=True, slots=True)
class PageUrl:
    host: str
    path: str
    utm_source: str | None
    utm_medium: str | None
    utm_campaign: str | None


def normalize_host(hostname: str) -> str:
    return hostname.lower().removeprefix("www.")


def _clean(value: str | None, max_length: int = MAX_UTM_LENGTH) -> str | None:
    if value is None:
        return None
    value = value.strip()
    return value[:max_length] or None


def parse_page_url(url: str) -> PageUrl:
    """Parse the page URL an event was recorded on. Raises ValueError if it is unusable."""
    parts = urlsplit(url.strip())
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise ValueError("url must be an absolute http(s) URL")
    path = parts.path or "/"
    if len(path) > MAX_PATH_LENGTH:
        raise ValueError(f"path is longer than {MAX_PATH_LENGTH} characters")
    query = parse_qs(parts.query)
    return PageUrl(
        host=normalize_host(parts.hostname),
        path=path,
        utm_source=_clean(query.get("utm_source", [None])[0]),
        utm_medium=_clean(query.get("utm_medium", [None])[0]),
        utm_campaign=_clean(query.get("utm_campaign", [None])[0]),
    )


def referrer_host(referrer: str | None, page_host: str) -> str | None:
    """The referring site's host, or None for direct traffic and same-site navigation."""
    if not referrer:
        return None
    try:
        parts = urlsplit(referrer.strip())
        hostname = parts.hostname
    except ValueError:  # e.g. malformed IPv6 brackets
        return None
    if parts.scheme not in ("http", "https") or not hostname:
        return None
    host = normalize_host(hostname)
    return None if host == page_host else host
