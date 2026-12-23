"""Static reader evidence and at most one candidate work. Neither function makes requests."""

import re
from html.parser import HTMLParser
from urllib.parse import urljoin

import httpx

from web_openness.article_text import _P_BREAKS, MAX_DOCUMENT_CHARS, _Paragraphs
from web_openness.meter_notice import (
    _MEMBERSHIP,
    _NOTICE,
    _PURCHASE_ACCESS,
    _SUBSCRIPTION,
    _VOID,
    hidden_or_conditional,
)
from web_openness.probes.page_signals import (
    LOGIN_NOTICE,
    NOTICE_BOUNDARIES,
    PAID_GATE_HEADING,
    PageSignalsHTMLParser,
)
from web_openness.static_html import parse_static_html
from web_openness.work_declarations import ARTICLE_TYPES, StructuredFindings, work_declarations

_SKIP = {
    "script",
    "style",
    "template",
    "noscript",
    "nav",
    "footer",
    "aside",
    "form",
    "button",
    "svg",
    "math",
    "iframe",
    "title",
    "textarea",
    "dialog",
}
_HEADINGS = {"h1", "h2", "h3", "h4"}
_STORY = re.compile(r"/(?:articles?|stories|story|posts?|20\d\d/\d\d/\d\d)/[^/]+", re.I)
_SLUG = re.compile(r"/\w+(?:-\w+){2,}(?:\.html?)?$", re.I)
_UNSAFE = re.compile(r"[\\%?#;\s\x00-\x1f]|(?:^|/)\.\.(?:/|$)")
_NON_WORK = re.compile(
    r"(?:^|/)(?:account|admin|api|auth|authors?|buy|cart|category|checkout|comments?"
    r"|delete|download|edit|feed|join|log[-_]?(?:in|out)|membership|oauth|pay|profile"
    r"|register|search|share|sign[-_]?(?:in|out|up)|subjects?|subscribe|subscription"
    r"|tags?|topics?|unsubscribe|users?|wp-admin|wp-login)"
    r"(?:[./_-]|$)",
    re.I,
)
_FREE_SIGNUP = re.compile(
    r"(?:register|sign up|subscribe) for free to (?:read|unlock) the rest"
    r"(?: and get new issues by email)?[.!]?",
    re.I,
)
_GATE_LINES = (
    LOGIN_NOTICE,
    PAID_GATE_HEADING,
    _FREE_SIGNUP,
    _SUBSCRIPTION,
    _NOTICE,
    _PURCHASE_ACCESS,
    _MEMBERSHIP,
)
_DISCUSSION = {"comments", "comments-area", "comment-list", "comment-thread", "comment-body"}
_STORY_TYPES = {f"https://schema.org/{name}" for name in ARTICLE_TYPES}


class _Links(HTMLParser):
    def __init__(self, *, limit: int | None = 256) -> None:
        super().__init__()
        self.limit = limit
        self.base: str | None = None
        self.skipped: list[str] = []
        self.articles = self.headings = 0
        self.candidates: list[tuple[int, str]] = []
        self.nofollow = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        values = {name: value or "" for name, value in reversed(attrs)}
        if tag == "base" and "href" in values and self.base is None:
            # Even a hidden base can change what a relative link means. Abstain
            # when its context makes the browser's interpretation uncertain.
            self.base = "#" if self.skipped else values["href"]
        if self.skipped:
            if tag == self.skipped[-1]:
                self.skipped.append(tag)
            return
        if tag == "meta" and values.get("name", "").strip().lower() in {
            "robots",
            "webopennessobservatory",
        }:
            rules = re.split(r"[,\s]+", values.get("content", "").lower())
            self.nofollow |= "nofollow" in rules or "none" in rules
        if tag in _SKIP or hidden_or_conditional(values):
            if tag not in _VOID:
                self.skipped.append(tag)
            return
        self.articles += tag == "article"
        self.headings += tag in _HEADINGS
        if tag != "a" or (self.limit is not None and len(self.candidates) >= self.limit):
            return
        href = values.get("href", "").strip()
        rel = set(values.get("rel", "").lower().split())
        if (
            not href
            or len(href) > 1024
            or {"download", "onclick", "ping", "data-method"} & values.keys()
            or values.get("role", "").lower() == "button"
            or rel & {"nofollow", "sponsored", "ugc", "external", "author", "tag"}
        ):
            return
        self._candidate(href, rel, values)

    def _candidate(self, href: str, rel: set[str], values: dict[str, str]) -> None:
        # Prefer explicit permalinks, then article headings, then other story paths.
        priority = 0 if "bookmark" in rel else 1 if self.articles and self.headings else 2
        if (
            priority < 2
            or _STORY.search(href)
            or (
                (self.articles or self.headings or re.search(r"/(?:blog|news)/", href, re.I))
                and _SLUG.search(href.rstrip("/"))
            )
        ):
            self.candidates.append((priority, href))

    def handle_endtag(self, tag: str) -> None:
        if self.skipped:
            if self.skipped[-1] == tag:
                self.skipped.pop()
        else:
            self.articles = max(0, self.articles - (tag == "article"))
            self.headings = max(0, self.headings - (tag in _HEADINGS))


def choose_work(html: str, url: str) -> str | None:
    """Return the first link at the best tier; caller must still enforce safety and robots."""
    if len(html) > MAX_DOCUMENT_CHARS or "\ufffd" in html:
        return None
    parser = _Links()
    if not parse_static_html(parser, html) or parser.nofollow:
        return None
    try:
        origin = httpx.URL(url)
        if (
            not origin.host
            or origin.scheme not in {"http", "https"}
            or origin.userinfo
            or origin.port
        ):
            return None
        if _UNSAFE.search(parser.base or "") or _UNSAFE.search(url):
            return None
        base = urljoin(url, parser.base or "")
    except (ValueError, httpx.InvalidURL):
        return None
    for _, href in sorted(parser.candidates, key=lambda item: item[0]):
        if _UNSAFE.search(href):
            continue
        try:
            link = httpx.URL(urljoin(base, href))
        except (ValueError, httpx.InvalidURL):
            continue
        path = link.path.rstrip("/")
        if (
            (link.scheme, link.host) != (origin.scheme, origin.host)
            or link.userinfo
            or link.port
            or not path
            or path == origin.path.rstrip("/")
            or _NON_WORK.search(path)
            or re.search(r"\.(?!html?$)[^/]+$", path, re.I)
        ):
            continue
        return str(link)
    return None


class _Notices(PageSignalsHTMLParser):
    free_signup = False

    def handle_endtag(self, tag: str) -> None:
        # Reuse the bounded sign-in text before it is cleared at a block boundary.
        if tag in NOTICE_BOUNDARIES and self.meter_notice.accepts_notice:
            self.free_signup |= bool(_FREE_SIGNUP.fullmatch(" ".join(self._login_text.split())))
        super().handle_endtag(tag)


class _Body(_Paragraphs):
    """Unlike a raw browser diff, omit explicitly hidden branches from the prose count."""

    def __init__(self, region: str) -> None:
        super().__init__(region)
        self.meta: dict[str, list[str]] = {"og:type": [], "og:url": [], "og:title": []}
        self.in_head = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        # A second button implicitly closes the first. A missing </button>
        # in a share bar must not swallow the rest of the article.
        if tag == "button" and self.excluded and self.excluded[-1] == "button":
            self.excluded.pop()
        values = {name: value or "" for name, value in reversed(attrs)}
        if tag not in _VOID and (
            tag in {"form", "button", "textarea", "figure", "dialog", "iframe", "title"}
            or hidden_or_conditional(values)
            or values.get("id", "").lower() in _DISCUSSION
            or _DISCUSSION.intersection(values.get("class", "").lower().split())
            or "comment" in values.get("itemprop", "").split()
            or (self.excluded and self.excluded[-1] == tag)
        ):
            # Filtered blocks also close a preceding paragraph.
            if tag in _P_BREAKS and not self.excluded:
                self.in_paragraph = False
            self.excluded.append(tag)
        else:
            super().handle_starttag(tag, attrs)
        if tag == "head" and not self.excluded:
            self.in_head = True
        if tag == "meta" and self.in_head and not self.excluded:
            key = values.get("property", "").lower()
            if key in self.meta:
                self.meta[key].append(values.get("content", "").strip())

    def handle_endtag(self, tag: str) -> None:
        if tag == "head":
            self.in_head = False
        super().handle_endtag(tag)


class _DeclaredStory(_Body):
    """A publisher-confirmed story may contain article elements for related cards."""

    def __init__(self, region: str) -> None:
        super().__init__(region)
        self.in_heading = False
        self.headings: list[list[str]] = []
        self.typed_article = False
        self.marked_headline = False
        self.body_tag: str | None = None
        self.body_depth = self.body_paragraphs = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        # Child lists in an already excluded nav or footer cannot bound the story.
        if not self.excluded and (
            tag in {"ul", "ol", "dl"}
            or (tag == "article" and (self.region == "main" or self.in_article))
        ):
            self.in_paragraph = False
            self.excluded.append(tag)
            return
        super().handle_starttag(tag, attrs)
        if self.in_article and self.region == "article" and not self.excluded:
            values = dict(reversed(attrs))
            if tag == "article":
                self.typed_article = (
                    "itemscope" in values
                    and "itemid" not in values
                    and values.get("itemtype") in _STORY_TYPES
                )
            if self.typed_article and tag in {"div", "section"} and not self.body_tag:
                if values.get("itemprop") == "articleBody" and "itemscope" not in values:
                    self.body_tag = tag
                    self.body_depth = 1
            elif tag == self.body_tag and self.body_depth:
                self.body_depth += 1
            elif tag == "p" and self.body_depth:
                self.body_paragraphs += 1
        if tag == "h1" and self.in_article and all(t == "header" for t in self.excluded):
            self.in_heading = True
            self.headings.append([])
            self.marked_headline = self.typed_article and dict(attrs).get("itemprop") == "headline"

    def handle_data(self, data: str) -> None:
        if self.in_heading and all(t == "header" for t in self.excluded):
            self.headings[-1].append(data)
        super().handle_data(data)

    def handle_endtag(self, tag: str) -> None:
        if tag == self.body_tag and self.body_depth and not self.excluded:
            self.body_depth -= 1
        if tag == "h1":
            self.in_heading = False
        super().handle_endtag(tag)

    def matches(self, url: str, work: StructuredFindings | None) -> bool:
        if self.region == "main" and len(self.works) != 1:
            return False
        if self.in_heading or self.in_head or len(self.meta["og:title"]) > 1:
            return False
        if self.meta["og:type"] != ["article"] or self.meta["og:url"] != [url]:
            return False
        titles = [" ".join("".join(parts).split()) for parts in self.headings]
        if not titles and work and work.article_body and self.region == "article":
            # Some publishers put the headline outside the article. Require
            # two full opening paragraphs from the exact page's JSON-LD.
            if len(self.works) != 1 or len(self.works[0]) < 2:
                return False
            first = [" ".join("".join(p).split()) for p in self.works[0][:2]]
            lead = " ".join(first)
            return bool(all(first) and len(lead) >= 400 and work.article_body.startswith(lead))
        if len(titles) == 2 and work and work.article_author and work.article_headline:
            # An author byline can itself be an h1. Both titles must be accounted for.
            return (
                work.article_author != work.article_headline
                and set(titles) == {work.article_author, work.article_headline}
                and self.meta["og:title"] == [work.article_headline]
            )
        if len(titles) != 1 or not titles[0]:
            return False
        # Social titles can differ from the headline in the article's own schema.
        return (
            self.meta["og:title"] == titles
            or (work is not None and titles[0] == work.article_headline)
            or (
                len(self.works) == 1
                and self.marked_headline
                and not self.body_depth
                and self.body_paragraphs >= 2
            )
        )


def reader_access(html: str, url: str, *, max_chars: int = MAX_DOCUMENT_CHARS) -> dict[str, object]:
    """Count paragraph text, not visibility or completeness. Supply complete HTML only."""
    return _read_with_paragraphs(html, url, max_chars=max_chars)[0]


def _read_with_paragraphs(
    html: str, url: str, *, max_chars: int = MAX_DOCUMENT_CHARS
) -> tuple[dict[str, object], tuple[str, ...]]:
    """Keep the exact lines for in-memory comparison only. Never serialize them."""
    result: dict[str, object] = {
        "prose": "unknown",
        "paragraphs": None,
        "characters": None,
        "free_declaration": "unknown",
        "notice": "unknown",
    }
    if not html.strip() or len(html) > max_chars or "\ufffd" in html:
        return result, ()
    parser = _Notices()
    if not parse_static_html(parser, html):
        return result, ()
    work = work_declarations(parser.json_ld_documents, url)
    free = set(work.accessible_for_free)
    if not (work.ambiguous or work.free_unrecognized or parser.json_ld_incomplete or len(free) > 1):
        result["free_declaration"] = ("yes" if True in free else "no") if free else "unstated"

    meter = parser.meter_notice
    if not meter.disabled:
        paid = (
            parser.paid_notice
            or parser.purchase_notice.found
            or meter.found
            or "text:meter-purchase-prompt" in meter.promotion_markers
            or PAID_GATE_HEADING.fullmatch(meter.selected_ghost_heading)
        )
        subscription = (
            meter.subscription_notice or "text:membership-offer" in meter.promotion_markers
        )
        notice = "paid" if paid else "subscription" if subscription else "none"
        if parser.free_signup:
            notice = "unknown" if paid else "free_registration"
        if parser.login_notice and notice != "unknown":
            notice = "both" if notice != "none" else "sign_in"
        result["notice"] = notice

    body = _Body("article")
    if (
        not parse_static_html(body, html)
        or body.in_article
        or body.excluded
        or body.has_declarative_shadow
    ):
        return result, ()
    # A product description can use <article> for layout. Preserve pay/login
    # notices, but don't report description paragraphs as editorial content.
    if body.meta["og:type"] in (["product"], ["product.group"]) and body.meta["og:url"] == [url]:
        result["non_article"] = "product"
        return result, ()
    inferred = body.nested or (len(body.works) != 1 and len(body.headlined) != 1)
    if inferred:
        if len(body.headlined) > 1 or "og:type" not in html:
            return result, ()
        linked = None if parser.json_ld_incomplete else work
        story = _DeclaredStory("article" if body.headlined else "main")
        if not parse_static_html(story, html):
            return result, ()
        # Keep a main with its own headline ahead of articles used as cards.
        if not story.headings and body.nested and linked and linked.article_body:
            story = _DeclaredStory("article")
            if not parse_static_html(story, html):
                return result, ()
        if not story.matches(url, linked):
            return result, ()
        if story.nested or story.in_article or story.excluded or story.has_declarative_shadow:
            return result, ()
        body = story
    paragraphs = body.works[next(iter(body.headlined), 0)]
    lines = (" ".join("".join(parts).split()) for parts in paragraphs)
    text = tuple(line for line in lines if line and not any(p.fullmatch(line) for p in _GATE_LINES))
    count, chars = len(text), sum(map(len, text))
    # Descriptive bins only. Even a long introduction may be a preview.
    prose = "substantial" if count >= 2 and chars >= 400 else "short" if chars else "none"
    if inferred and prose != "substantial":
        return result, ()
    result.update(prose=prose, paragraphs=count, characters=chars)
    return result, text
