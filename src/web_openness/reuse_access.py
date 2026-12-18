"""Literal reuse and price evidence. No license retrieval or permission inference."""

import re
from html.parser import HTMLParser
from urllib.parse import urlsplit

from web_openness.agent_access import link_relations
from web_openness.client import MAX_STORED_HEADER_CHARS

# AIPREF vocabulary -09 and attachment -05, both drafts. Accept the simple
# dictionary subset; never salvage an apparent preference inside a quoted value.
_MEMBER = re.compile(r"([a-z*][a-z0-9_.*-]*)(?:=([a-zA-Z*][a-zA-Z0-9_.*-]*))?")
# The -01 draft used "ai" for training. Keep that spelling distinct from "train-ai".
_USES = {"train-ai", "ai-use", "search", "ai"}
_HEAD_TAGS = {
    "html",
    "head",
    "base",
    "basefont",
    "bgsound",
    "link",
    "meta",
    "noframes",
    "noscript",
    "script",
    "style",
    "template",
    "title",
}
_RSL = "application/rsl+xml"


def _url(value: str) -> bool:
    if any(c.isspace() or ord(c) < 32 or c in '<>"\\' for c in value):
        return False
    try:
        url = urlsplit(value)
        _ = url.port
        return url.scheme in {"http", "https"} and bool(url.hostname) and url.username is None
    except ValueError:
        return False


def _rsl_link(href: str, attrs: dict[str, str]) -> bool:
    return (
        "license" in attrs.get("rel", "").lower().split()
        and attrs.get("type", "").strip().lower() == _RSL
        and _url(href)
    )


class _ReuseHTML(HTMLParser):
    CDATA_CONTENT_ELEMENTS = (  # type: ignore[misc]
        *HTMLParser.CDATA_CONTENT_ELEMENTS,
        "title",
        "textarea",
        "noscript",
        "iframe",
        "xmp",
        "noembed",
        "noframes",
    )

    def __init__(self, *, payment_page: bool = False) -> None:
        super().__init__()
        self.payment_page = payment_page
        self.payment_hosts: set[str] = set()
        self.reservations: set[str] = set()
        self.hints: set[str] = set()
        self.inert: list[str] = []
        self.in_body = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if not self.inert and tag not in _HEAD_TAGS:
            self.in_body = True  # A body can start without a literal <body> tag.
        if tag in {"template", "svg", "math"}:
            self.inert.append(tag)
        if self.inert:
            return
        if self.payment_page:
            if tag == "a":
                href = (dict(reversed(attrs)).get("href") or "").strip()
                if _url(href) and href.lower().startswith("https://"):
                    self.payment_hosts.add(urlsplit(href).netloc.lower())
            return
        if tag not in {"meta", "link", "script"}:
            return
        a = {k: v or "" for k, v in reversed(attrs)}
        if tag == "meta" and not self.in_body and a.get("name", "").lower() == "tdm-reservation":
            value = a.get("content", "").strip()
            self.reservations.add(value if value in {"0", "1"} else "unknown")
        if tag == "link" and _rsl_link(a.get("href", "").strip(), a):
            self.hints.add("rsl_html_link")
        if tag == "script" and a.get("type", "").strip().lower() == _RSL:
            self.hints.add("rsl_script_type")

    def handle_data(self, data: str) -> None:
        if not (self.in_body or self.inert or self.cdata_elem) and data.lstrip("\ufeff").strip():
            self.in_body = True

    def handle_endtag(self, tag: str) -> None:
        if self.inert and self.inert[-1] == tag:
            self.inert.pop()
        if not self.inert and tag == "head":
            self.in_body = True


def reuse_access(
    html: str, headers: dict[str, str], robots: str, status: int | None
) -> dict[str, object]:
    """Sparse findings on complete inputs. Robots values are not resolved by path or bot.

    Unrecognized syntax is not permission. RSL signals identify links or type labels,
    not validated licenses. No source text, destination URL or payment token is returned.
    """
    result: dict[str, object] = {}
    headers = {key.lower(): v for key, v in headers.items()}
    page = _ReuseHTML(payment_page=status == 402)
    unknown: set[str] = set()
    usage: dict[str, dict[str, set[str]]] = {}
    tdm: dict[str, list[str]] = {}

    def preferences(source: str, text: str) -> None:
        # Structured Fields uses the last occurrence of a key in one dictionary.
        values: dict[str, str] = {}
        for item in text.split(","):
            match = _MEMBER.fullmatch(item.strip(" \t"))
            if not match:
                unknown.add("content_usage_" + source)
                return
            if match[1] in _USES:
                values[match[1]] = match[2] if match[2] in {"y", "n"} else "unknown"
        if not values:
            unknown.add("content_usage_" + source)
        for key, value in values.items():
            usage.setdefault(source, {}).setdefault(key, set()).add(value)

    in_group = False
    managed = marked = False
    for line in robots.lstrip("\ufeff").splitlines():
        # Retain the literal template label, not a claim about who chose the policy.
        marker = line.strip().lower()
        if marker == "# begin cloudflare managed content":
            managed, marked = True, False
        elif marker == "# end cloudflare managed content":
            if managed and marked:
                result["content_signal_template"] = "cloudflare"
            managed = False
        key, sep, value = line.partition("#")[0].partition(":")
        if not sep:
            continue
        key, value = key.strip().lower(), value.strip()
        if key == "user-agent":
            in_group = bool(value)
        elif managed and key == "content-signal" and value:
            marked = True
        elif key == "license" and _url(value):
            page.hints.add("robots_license")
        elif key == "content-usage" and in_group:
            if value.startswith("/"):
                parts = value.split(maxsplit=1)
                preferences("robots_path", parts[1] if len(parts) == 2 else "")
            else:
                preferences("robots", value)

    success = status is not None and 200 <= status < 300
    if success or status == 402:
        try:
            page.feed(html)
            page.close()
        except AssertionError:  # HTMLParser on malformed marked sections.
            unknown.add("html")
        if page.inert:
            unknown.add("html")
        if {"app.tollbit.com", "docs.tollbit.com"} <= page.payment_hosts:
            result["payment_page_links"] = "tollbit"
    if success:
        if page.reservations:
            tdm["meta"] = sorted(page.reservations)
        if "tdm-reservation" in headers:
            raw = headers["tdm-reservation"]
            value = raw.strip() if len(raw) < MAX_STORED_HEADER_CHARS else ""
            tdm["header"] = [value if value in {"0", "1"} else "unknown"]
        if "content-usage" in headers:
            value = headers["content-usage"]
            preferences("header", value if len(value) < MAX_STORED_HEADER_CHARS else "")
    if status == 402 and "crawler-price" in headers:
        raw = headers["crawler-price"]
        price = re.fullmatch(r"USD ([0-9]{1,12}(?:\.[0-9]{1,12})?)", raw.strip())
        if price and len(raw) < MAX_STORED_HEADER_CHARS:
            result["crawler_price_usd"] = price[1]
        else:
            unknown.add("crawler_price")
    link = headers.get("link", "")
    if (success or status == 402) and _RSL in link.lower():
        try:
            if len(link) >= MAX_STORED_HEADER_CHARS:
                raise ValueError("possibly truncated Link header")
            relations = list(link_relations(link))  # Validate the entire field before accepting it.
            if any(_rsl_link(href, attrs) for href, attrs in relations):
                page.hints.add("rsl_http_link")
        except ValueError:
            unknown.add("rsl_http_link")
    if usage:
        result["content_usage"] = {
            source: {key: sorted(values) for key, values in terms.items()}
            for source, terms in usage.items()
        }
    if tdm:
        result["tdm_reservation"] = tdm
    if page.hints:
        result["license_hints"] = sorted(page.hints)
    if unknown:
        result["unrecognized"] = sorted(unknown)
    return result
