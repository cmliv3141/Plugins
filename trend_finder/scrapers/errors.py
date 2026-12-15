"""Exceptions raised by the scrapers."""


class ScrapeError(Exception):
    """A source could not be read (blocked, changed layout, login wall, network)."""


class RateLimited(ScrapeError):
    """The platform told us to slow down (HTTP 429, 'too many requests', captcha)."""


RATE_LIMIT_MARKERS = (
    "429",
    "too many requests",
    "rate limit",
    "rate-limit",
    "ratelimit",
    "captcha",
    "please wait a few minutes",
    "slow down",
)


def looks_rate_limited(message: str) -> bool:
    m = message.lower()
    return any(marker in m for marker in RATE_LIMIT_MARKERS)
