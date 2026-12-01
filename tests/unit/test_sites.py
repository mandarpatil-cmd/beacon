import pytest

from beacon.sites import normalize_domain, normalize_origin


@pytest.mark.parametrize(
    ("origin", "expected"),
    [
        ("https://Example.com", "https://example.com"),
        ("https://example.com/", "https://example.com"),
        ("https://example.com:443", "https://example.com"),
        ("http://localhost:8080", "http://localhost:8080"),
        ("http://example.com:80", "http://example.com"),
    ],
)
def test_origins_are_normalised_to_what_browsers_send(origin: str, expected: str) -> None:
    assert normalize_origin(origin) == expected


@pytest.mark.parametrize(
    "origin", ["example.com", "ftp://example.com", "https://example.com/blog", "https://"]
)
def test_invalid_origins_are_rejected(origin: str) -> None:
    with pytest.raises(ValueError, match="origin"):
        normalize_origin(origin)


def test_domains_are_lowercased_without_www() -> None:
    assert normalize_domain(" WWW.Example.COM ") == "example.com"


@pytest.mark.parametrize("domain", ["", "https://example.com", "example.com/blog", "a b"])
def test_invalid_domains_are_rejected(domain: str) -> None:
    with pytest.raises(ValueError, match="domain"):
        normalize_domain(domain)
