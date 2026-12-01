"""User-agent parsing: browser, OS, device class and bot detection.

Parsing uses ua-parser (the uap-core rules, with the Rust-backed resolver; about 30 µs per
string). Real traffic repeats a small set of user-agent strings, so results are also kept
in an LRU cache.

Bots: the parser's own verdict (device family "Spider"), headless automation browsers,
and requests with no user agent at all. Command-line clients such as curl are *not*
dropped: they are not crawlers, and the README's quickstart sends events with curl.
"""

from dataclasses import dataclass
from functools import lru_cache
from typing import Literal

from ua_parser import parse

MAX_USER_AGENT_LENGTH = 512
"""Longer strings are truncated before parsing (and before hashing into visitor_id)."""

Device = Literal["desktop", "mobile", "tablet"]

_HEADLESS_FAMILIES = frozenset({"HeadlessChrome", "PhantomJS"})
_MOBILE_OS = frozenset({"iOS", "Android"})


@dataclass(frozen=True, slots=True)
class ClientInfo:
    browser: str
    os: str
    device: Device
    is_bot: bool


def _device(user_agent: str, os_family: str, device_family: str) -> Device:
    """uap-core names device *models*, not classes, so the class is derived:

    tablets identify as iPad, say "Tablet", or are Android without the "Mobile" token
    (Google's documented convention for Android tablets); phones are the remaining iOS and
    Android devices or anything that says "Mobile"; everything else is a desktop.
    """
    if device_family == "iPad" or "Tablet" in user_agent:
        return "tablet"
    if os_family == "Android" and "Mobile" not in user_agent:
        return "tablet"
    if os_family in _MOBILE_OS or "Mobile" in user_agent:
        return "mobile"
    return "desktop"


@lru_cache(maxsize=4096)
def parse_user_agent(user_agent: str) -> ClientInfo:
    user_agent = user_agent[:MAX_USER_AGENT_LENGTH]
    result = parse(user_agent)
    browser = result.user_agent.family if result.user_agent else "Other"
    os_family = result.os.family if result.os else "Other"
    device_family = result.device.family if result.device else "Other"
    is_bot = not user_agent.strip() or device_family == "Spider" or browser in _HEADLESS_FAMILIES
    return ClientInfo(
        browser=browser,
        os=os_family,
        device=_device(user_agent, os_family, device_family),
        is_bot=is_bot,
    )
