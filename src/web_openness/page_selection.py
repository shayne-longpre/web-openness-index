"""Freeze candidate work URLs from a single saved homepage, without fetching them."""

import re
from dataclasses import dataclass
from urllib.parse import urljoin

import httpx

from web_openness.client import MAX_STORED_HEADER_CHARS
from web_openness.frame import selection_key
from web_openness.reader_access import _NON_WORK, _UNSAFE, _Links
from web_openness.static_html import parse_static_html

_TIERS = ("permalink", "article_heading", "story_path")
_INDEX = re.compile(r"/(?:index(?:\.html?)?|archive|articles?|blog|news|posts?|stories)$", re.I)
# urljoin otherwise turns e.g. "https:///articles/a" into a local link.
_AMBIGUOUS = re.compile(r"^(?:[a-z][a-z0-9+.-]*:(?!//)|(?:https?:)?///)|[<>@\x7f]", re.I)


@dataclass(frozen=True)
class PageSelection:
    status: str
    urls: tuple[str, ...] = ()
    eligible: int = 0
    tier: str | None = None

    @property
    def probability(self) -> float | None:
        """Conditional inclusion under a random seed, within this homepage's best tier."""
        return len(self.urls) / self.eligible if self.eligible else None


def select_pages(
    home_url: str,
    html: str | None,
    *,
    seed: str,
    limit: int = 1,
    service_only: bool = False,
    robots_tags: tuple[str, ...] = (),
) -> PageSelection:
    """Supply complete, unchallenged root HTML or None. Recheck policy before any visit."""
    if not seed.strip() or type(limit) is not int or not 1 <= limit <= 10:
        raise ValueError("set a nonempty seed and a page limit from 1 to 10")
    if service_only:
        return PageSelection("service_only")
    if (
        not html
        or len(html) > 1_500_000
        or not html.strip()
        or "\ufffd" in html
        or len(robots_tags) >= 32
        or any(len(t) >= MAX_STORED_HEADER_CHARS for t in robots_tags)
    ):
        return PageSelection("unavailable")
    # Never take just a prefix: the last tag can be nofollow, and source order can change.
    parser = _Links(limit=None)
    if not parse_static_html(parser, html) or parser.skipped:
        return PageSelection("unavailable")
    if parser.nofollow or any(re.search(r"\b(?:nofollow|none)\b", t, re.I) for t in robots_tags):
        return PageSelection("no_follow")
    try:
        origin = httpx.URL(home_url)
        if (
            origin.scheme != "https"
            or not origin.host
            or origin.userinfo
            or origin.port is not None
            or origin.path != "/"
            or any(_UNSAFE.search(s) or _AMBIGUOUS.search(s) for s in (home_url, parser.base or ""))
        ):
            return PageSelection("unavailable")
        base = urljoin(home_url, parser.base or "")
        resolved = httpx.URL(base)
        if (
            resolved.scheme != "https"
            or resolved.host != origin.host
            or resolved.userinfo
            or resolved.port is not None
        ):
            return PageSelection("unavailable")
    except (ValueError, httpx.InvalidURL):
        return PageSelection("unavailable")

    tiers: list[set[str]] = [set() for _ in _TIERS]
    for level, href in parser.candidates:
        if _UNSAFE.search(href) or _AMBIGUOUS.search(href):
            continue
        try:
            link = httpx.URL(urljoin(base, href))
        except (ValueError, httpx.InvalidURL):
            continue
        path = link.path.rstrip("/")
        if (
            link.scheme != "https"
            or link.host != origin.host
            or link.userinfo
            or link.port is not None
            or not path
            or _NON_WORK.search(path)
            or _INDEX.search(path)
            or re.search(r"\.(?!html?$)[^/]+$", path, re.I)
        ):
            continue
        tiers[level].add(str(link))

    for tier, urls in zip(_TIERS, tiers, strict=True):
        if urls:
            chosen = sorted(urls, key=lambda url: (selection_key(seed, url), url))
            return PageSelection("selected", tuple(chosen[:limit]), len(urls), tier)
    return PageSelection("no_candidates")
