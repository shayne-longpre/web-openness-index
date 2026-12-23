"""Freeze candidate work URLs from a single saved homepage, without fetching them."""

import re
from dataclasses import dataclass
from urllib.parse import urljoin

import httpx

from web_openness.client import MAX_STORED_HEADER_CHARS
from web_openness.frame import selection_key
from web_openness.reader_access import _HEADINGS, _NON_WORK, _SLUG, _UNSAFE, _Links
from web_openness.redirects import recovery_url
from web_openness.static_html import parse_static_html

_TIERS = ("permalink", "article_heading", "story_path", "document_path", "detail_path")
_DETAIL_TIER = _TIERS.index("detail_path")
_INDEX = re.compile(r"/(?:index(?:\.html?)?|archive|articles?|blog|news|posts?|stories)$", re.I)
# urljoin otherwise turns e.g. "https:///articles/a" into a local link.
_AMBIGUOUS = re.compile(r"^(?:[a-z][a-z0-9+.-]*:(?!//)|(?:https?:)?///)|[<>@\x7f]", re.I)
_NON_CONTENT = re.compile(
    r"(?:^|/)(?:about|activate|add|apply|brands?|cancel|catalog|checkout|collections?|confirm"
    r"|contact|create|donate|help|invite|legal|orders?|password|payment|privacy|products?|promo"
    r"|purchase|redirect|remove|reset|save|session|settings|shop|submit|support|terms|token"
    r"|update|upload|verify)(?:[./_-]|$)|[a-z0-9]{32,}",
    re.I,
)
_WORK_PATH = re.compile(
    r"/(?:wiki/[\w-]+|(?:questions|threads)/\d+(?:/[\w-]+)?|t/[\w-]+/\d+"
    r"|(?:docs?|documentation|guides?|tutorials?)/[\w-]+/[\w-]+"
    r"|(?:news|blogs?|reports?|features?)/(?:[\w-]+/)*(?:\d{4,}|\w+(?:-\w+){2,}))"
    r"(?:\.html?)?/?$",
    re.I,
)

# A route is a sampling hint, never evidence about the page behind it.
_DETAIL = re.compile(
    r"^/(?:[a-z]{2}(?:-[a-z]{2})?/)?(?:"
    r"(?P<product>products?/[\w-]+)"
    r"|(?P<discussion>(?:questions|threads)/\d+(?:/[\w-]+)?|t/[\w-]+/\d+"
    r"|threads/[\w-]+\.\d+)"
    r"|(?P<reference>(?:wiki|docs?|documentation|guides?|tutorials?|reference|manual)"
    r"(?:/[\w-]+){1,4})"
    r"|(?P<article>(?:articles?|stories|story|posts?)/[\w-]+|(?:news|blogs?|features?|reports?)"
    r"/(?:[\w-]+/){0,3}(?:\d{4,}|\w+(?:-\w+){2,})|20\d\d/\d\d/\d\d/[\w-]+)"
    r"|(?P<video>videos?/(?:[\w-]+/)?(?:\d{4,}|\w+(?:-\w+){2,}))"
    r")(?:\.html?)?$",
    re.ASCII | re.I,
)
_ACTION = re.compile(
    r"(?:^|/)(?:(?:all|browse|compare|new|recommendations|reviews)(?:[./]|$)|"
    r"(?:follow|wishlist|quick[-_]?view|add[-_]?to[-_]?cart|unfollow|vote)(?:[./_-]|$))",
    re.I,
)


class _WorkLinks(_Links):
    """V2 also recognizes linked cards where the headline is inside the anchor."""

    anchor: str | None = None

    def _candidate(self, href: str, rel: set[str], values: dict[str, str]) -> None:
        if {"data-action", "formaction", "formmethod"} & values.keys():
            return
        self.anchor = href
        super()._candidate(href, rel, values)
        if "headline" in values.get("itemprop", "").split():
            self.candidates.append((1, href))
        elif _WORK_PATH.search("/" + href):
            self.candidates.append((3, href))

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "a":
            self.anchor = None
        super().handle_starttag(tag, attrs)
        if self.anchor and tag in _HEADINGS and not self.skipped:
            if self.articles:
                self.candidates.append((1, self.anchor))
            elif _SLUG.search(self.anchor.rstrip("/")):
                self.candidates.append((2, self.anchor))

    def handle_endtag(self, tag: str) -> None:
        if tag == "a":
            self.anchor = None
        super().handle_endtag(tag)


class _DetailLinks(_WorkLinks):
    """Keep v2's tiers, then consider additional published, same-origin detail links."""

    def _candidate(self, href: str, rel: set[str], values: dict[str, str]) -> None:
        if {
            "data-submit",
            "data-remote",
            "data-turbo-method",
            "data-post",
            "data-add-to-cart",
            "data-cart-add",
            "data-checkout",
            "data-buy-now",
        } & values.keys():
            return
        super()._candidate(href, rel, values)
        if self.anchor:
            self.candidates.append((_DETAIL_TIER, href))


@dataclass(frozen=True)
class PageSelection:
    status: str
    urls: tuple[str, ...] = ()
    eligible: int = 0
    tier: str | None = None
    kinds: tuple[str, ...] = ()

    @property
    def probability(self) -> float | None:
        """Conditional inclusion under a random seed, within this homepage's best tier."""
        return len(self.urls) / self.eligible if self.eligible else None


def _https_at(link: httpx.URL, host: str) -> bool:
    return link.scheme == "https" and link.host == host and not link.userinfo and link.port is None


def _landing(home: str, base_href: str, extended: bool) -> tuple[httpx.URL, str] | None:
    if any(_UNSAFE.search(s) or _AMBIGUOUS.search(s) for s in (home, base_href)):
        return None
    try:
        origin = httpx.URL(home)
        base = urljoin(home, base_href)
        if (
            not origin.host
            or not _https_at(origin, origin.host)
            or not _https_at(httpx.URL(base), origin.host)
        ):
            return None
        if origin.path != "/" and not (
            extended and recovery_url(f"https://{origin.host}/", home, expanded=True) == home
        ):
            return None
        return origin, base
    except (ValueError, httpx.InvalidURL):
        return None


def select_pages(
    home_url: str,
    html: str | None,
    *,
    seed: str,
    limit: int = 1,
    service_only: bool = False,
    robots_tags: tuple[str, ...] = (),
    offline_comparison: bool = False,
    version: int = 1,
) -> PageSelection:
    """Draw before checking permission. Version 1 reproduces the original frozen shortlist."""
    if type(version) is not int or version not in (1, 2, 3):
        raise ValueError("unknown page selection version")
    if not seed.strip() or type(limit) is not int or not 1 <= limit <= 10:
        raise ValueError("set a nonempty seed and a page limit from 1 to 10")
    if service_only:
        return PageSelection("service_only")
    extended = version >= 2 or offline_comparison
    if (
        not html
        or len(html) > (4_000_000 if extended else 1_500_000)
        or not html.strip()
        or "\ufffd" in html
        or len(robots_tags) >= 32
        or any(len(t) >= MAX_STORED_HEADER_CHARS for t in robots_tags)
    ):
        return PageSelection("unavailable")
    # Never take just a prefix: the last tag can be nofollow, and source order can change.
    parser = {1: _Links, 2: _WorkLinks, 3: _DetailLinks}[version](limit=None)
    if not parse_static_html(parser, html) or parser.skipped:
        return PageSelection("unavailable")
    if parser.nofollow or any(re.search(r"\b(?:nofollow|none)\b", t, re.I) for t in robots_tags):
        return PageSelection("no_follow")
    landing = _landing(home_url, parser.base or "", extended)
    if not landing:
        return PageSelection("unavailable")

    origin, base = landing
    tiers: list[set[str]] = [set() for _ in _TIERS]
    kinds: dict[str, str] = {}
    for level, href in parser.candidates:
        if _UNSAFE.search(href) or _AMBIGUOUS.search(href):
            continue
        try:
            link = httpx.URL(urljoin(base, href))
        except (ValueError, httpx.InvalidURL):
            continue
        path = link.path.rstrip("/")
        detail = _DETAIL.fullmatch(path) if version == 3 else None
        kind = detail.lastgroup if detail else None
        fallback = level == _DETAIL_TIER
        if version == 3 and (_ACTION.search(path) or (fallback and not kind)):
            continue
        # A single product handle is the only exception to the product directory ban.
        checked = path.rsplit("/", 1)[-1] if fallback and kind == "product" else path
        if (
            not _https_at(link, origin.host)
            or not path
            or path == origin.path.rstrip("/")
            or _NON_WORK.search(path)
            or _INDEX.search(path)
            or (version >= 2 and (_NON_CONTENT.search(checked) or "//" in path))
            or (kind != "discussion" and re.search(r"\.(?!html?$)[^/]+$", path, re.I))
        ):
            continue
        tiers[level].add(str(link))
        if version == 3:
            kinds[str(link)] = kind or "unspecified"

    for tier, urls in zip(_TIERS, tiers, strict=True):
        if urls:
            chosen = tuple(sorted(urls, key=lambda url: (selection_key(seed, url), url))[:limit])
            hints = tuple(kinds[url] for url in chosen) if version == 3 else ()
            return PageSelection("selected", chosen, len(urls), tier, hints)
    return PageSelection("no_candidates")
