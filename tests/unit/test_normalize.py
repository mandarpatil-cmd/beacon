import contextlib

import pytest
from hypothesis import given
from hypothesis import strategies as st

from beacon.normalize import MAX_PATH_LENGTH, parse_page_url, referrer_host


def test_query_string_and_fragment_are_dropped_but_utm_parameters_are_kept() -> None:
    page = parse_page_url(
        "https://WWW.Example.com/pricing?token=secret&utm_source=newsletter"
        "&utm_medium=email&utm_campaign=%20launch%20#plans"
    )
    assert page.host == "example.com"
    assert page.path == "/pricing"
    assert (page.utm_source, page.utm_medium, page.utm_campaign) == (
        "newsletter",
        "email",
        "launch",
    )


def test_a_bare_origin_is_the_root_path() -> None:
    page = parse_page_url("https://example.com")
    assert page.path == "/"
    assert page.utm_source is None


@pytest.mark.parametrize(
    "url", ["/relative", "ftp://example.com/file", "javascript:alert(1)", "https://", ""]
)
def test_unusable_urls_are_rejected(url: str) -> None:
    with pytest.raises(ValueError, match="absolute http"):
        parse_page_url(url)


def test_paths_longer_than_the_limit_are_rejected() -> None:
    with pytest.raises(ValueError, match="longer than"):
        parse_page_url("https://example.com/" + "a" * MAX_PATH_LENGTH)


@pytest.mark.parametrize(
    ("referrer", "expected"),
    [
        ("https://www.Google.com/search?q=beacon", "google.com"),
        ("https://news.ycombinator.com/item?id=1", "news.ycombinator.com"),
        ("https://www.example.com/other-page", None),  # same site
        ("", None),
        (None, None),
        ("android-app://com.slack", None),
        ("http://[::1", None),  # malformed
    ],
)
def test_referrer_host(referrer: str | None, expected: str | None) -> None:
    assert referrer_host(referrer, page_host="example.com") == expected


# --- Properties ------------------------------------------------------------------

hosts = st.from_regex(r"[a-z0-9]{1,20}(\.[a-z]{2,6}){1,2}", fullmatch=True)
url_text = st.text(
    alphabet=st.characters(codec="utf-8", exclude_characters="#?"),
    max_size=200,
)


@given(host=hosts, path=url_text, query=st.text(max_size=100), fragment=st.text(max_size=50))
def test_stored_paths_never_contain_a_query_or_fragment(
    host: str, path: str, query: str, fragment: str
) -> None:
    url = f"https://{host}/{path}?{query}#{fragment}"
    try:
        page = parse_page_url(url)
    except ValueError:
        return
    assert page.path.startswith("/")
    assert "?" not in page.path
    assert "#" not in page.path
    assert len(page.path) <= MAX_PATH_LENGTH


@given(st.text(max_size=300))
def test_arbitrary_input_is_either_parsed_or_rejected_with_value_error(text: str) -> None:
    with contextlib.suppress(ValueError):
        parse_page_url(text)


@given(st.text(max_size=300), hosts)
def test_referrer_host_never_raises_and_is_normalised(referrer: str, page_host: str) -> None:
    host = referrer_host(referrer, page_host)
    if host is not None:
        assert host == host.lower()
        assert not host.startswith("www.")
        assert host != page_host


@given(hosts)
def test_same_site_referrers_are_never_counted(host: str) -> None:
    assert referrer_host(f"https://www.{host.upper()}/anything", host) is None
