"""Static reader evidence and at most one candidate work. Neither function makes requests."""

import re
from html.parser import HTMLParser
from urllib.parse import urljoin

import httpx

from web_openness.article_text import MAX_DOCUMENT_CHARS, _Paragraphs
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
from web_openness.work_declarations import work_declarations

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
# A closing </p> is optional before these blocks. Text inside the next block
# is not part of the preceding paragraph.
_P_BREAKS = {
    "address",
    "article",
    "aside",
    "blockquote",
    "details",
    "div",
    "dl",
    "fieldset",
    "figcaption",
    "figure",
    "footer",
    "form",
    "h1",
    "h2",
    "h3",
    "h4",
    "h5",
    "h6",
    "header",
    "hgroup",
    "hr",
    "main",
    "menu",
    "nav",
    "ol",
    "p",
    "pre",
    "search",
    "section",
    "table",
    "ul",
}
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


def _parse(parser: HTMLParser, html: str) -> bool:
    try:
        parser.feed(html)
        parser.close()
    except AssertionError:  # HTMLParser raises on unsupported marked sections.
        return False
    return True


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
    if not _parse(parser, html) or parser.nofollow:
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

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in _P_BREAKS and not self.excluded:
            self.in_paragraph = False
        values = {name: value or "" for name, value in reversed(attrs)}
        if tag not in _VOID and (
            tag in {"form", "button", "textarea", "figure", "dialog", "iframe", "title"}
            or hidden_or_conditional(values)
            or (self.excluded and self.excluded[-1] == tag)
        ):
            self.excluded.append(tag)
        else:
            super().handle_starttag(tag, attrs)


class _ArticleMain(_Body):
    """Some stories live directly in main; their article elements are related-story cards."""

    def __init__(self) -> None:
        super().__init__("main")
        self.meta: dict[str, list[str]] = {"og:type": [], "og:url": [], "og:title": []}
        self.in_head = self.in_heading = False
        self.headings: list[list[str]] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in {"article", "ul", "ol", "dl"}:
            self.excluded.append(tag)
            return
        super().handle_starttag(tag, attrs)
        if tag == "head" and not self.excluded:
            self.in_head = True
        if tag == "meta" and self.in_head and not self.excluded:
            values = dict(reversed(attrs))
            key = values.get("property")
            if key and key in self.meta:
                self.meta[key].append(values.get("content") or "")
        if tag == "h1" and self.in_article and all(t == "header" for t in self.excluded):
            self.in_heading = True
            self.headings.append([])

    def handle_data(self, data: str) -> None:
        if self.in_heading and all(t == "header" for t in self.excluded):
            self.headings[-1].append(data)
        super().handle_data(data)

    def handle_endtag(self, tag: str) -> None:
        if tag == "head":
            self.in_head = False
        if tag == "h1":
            self.in_heading = False
        super().handle_endtag(tag)

    def matches(self, url: str) -> bool:
        if len(self.works) != 1 or len(self.headings) != 1 or self.in_heading or self.in_head:
            return False
        title = " ".join("".join(self.headings[0]).split())
        return bool(title) and self.meta == {
            "og:type": ["article"],
            "og:url": [url],
            "og:title": [title],
        }


def reader_access(html: str, url: str) -> dict[str, object]:
    """Count paragraph text, not visibility or completeness. Supply complete HTML only."""
    result: dict[str, object] = {
        "prose": "unknown",
        "paragraphs": None,
        "characters": None,
        "free_declaration": "unknown",
        "notice": "unknown",
    }
    if not html.strip() or len(html) > MAX_DOCUMENT_CHARS or "\ufffd" in html:
        return result
    parser = _Notices()
    if not _parse(parser, html):
        return result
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
        not _parse(body, html)
        or body.nested
        or body.in_article
        or body.excluded
        or body.has_declarative_shadow
    ):
        return result
    if len(body.works) != 1 and len(body.headlined) != 1:
        if body.headlined or "og:type" not in html:
            return result
        main = _ArticleMain()
        if not _parse(main, html) or not main.matches(url):
            return result
        if main.nested or main.in_article or main.excluded or main.has_declarative_shadow:
            return result
        body = main
    paragraphs = body.works[next(iter(body.headlined), 0)]
    lines = (" ".join("".join(parts).split()) for parts in paragraphs)
    lengths = [
        len(line) for line in lines if line and not any(p.fullmatch(line) for p in _GATE_LINES)
    ]
    count, chars = len(lengths), sum(lengths)
    # Descriptive bins only. Even a long introduction may be a preview.
    prose = "substantial" if count >= 2 and chars >= 400 else "short" if chars else "none"
    if body.region == "main" and prose != "substantial":
        return result
    result.update(prose=prose, paragraphs=count, characters=chars)
    return result
