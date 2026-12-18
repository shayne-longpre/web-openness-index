"""Context for slicing a study. Page hints never overwrite historical site labels."""

import re
import sqlite3
from collections import defaultdict
from html.parser import HTMLParser
from typing import Any

from web_openness.meter_notice import hidden_or_conditional
from web_openness.models import Observation
from web_openness.static_html import parse_static_html

_SCHEMA_HINTS = {
    "NewsMediaOrganization": "news_publisher",
    "EducationalOrganization": "education",
    "NewsArticle": "news",
    "DiscussionForumPosting": "forum",
    "QAPage": "forum",
    "BlogPosting": "blog",
    "Blog": "blog",
    "ScholarlyArticle": "research",
    "TechArticle": "documentation",
    "Product": "product",
    "Course": "education",
    "Recipe": "recipe",
    "Dataset": "dataset",
    "SoftwareSourceCode": "code",
}
_VOID = frozenset(
    [
        "area",
        "base",
        "br",
        "col",
        "embed",
        "hr",
        "img",
        "input",
        "link",
        "meta",
        "param",
        "source",
        "track",
        "wbr",
    ]
)


def catalog_labels(db: sqlite3.Connection) -> dict[str, dict[str, list[str]]]:
    """Return nonexclusive exact-host facets. Raw annotations stay in the source catalog."""
    labels: dict[str, dict[str, set[str]]] = defaultdict(lambda: defaultdict(set))
    for host, facet, value, source in db.execute("SELECT host, facet, value, source FROM label"):
        entry = labels[host]
        entry[facet].add(value)
        entry["sources"].add(source)
        if facet == "service_detail":
            for marker in ("blog", "forum", "news", "review"):
                if re.search(rf"(^|_){marker}s?(_|$)", value):
                    entry["function"].add(marker)
    for entry in labels.values():
        entry["function"].update(entry.get("service", set()) - {"other"})
        if not entry["function"] and "service" in entry:
            entry["function"].add("other")
    return {h: {k: sorted(v) for k, v in data.items() if v} for h, data in labels.items()}


class _Formats(HTMLParser):
    """Positive markup evidence only. No downloads, text retention or CSS inference."""

    CDATA_CONTENT_ELEMENTS = (  # type: ignore[misc]
        *HTMLParser.CDATA_CONTENT_ELEMENTS,
        "textarea",
        "title",
        "noscript",
        "iframe",
        "xmp",
    )

    def __init__(self) -> None:
        super().__init__()
        self.formats: set[str] = set()
        self.suppressed: list[str] = []
        self.player: str | None = None
        self.in_paragraph = False
        self.text_chars = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        a = {k: v or "" for k, v in reversed(attrs)}
        if (
            self.suppressed
            or hidden_or_conditional(a)
            or tag
            in {
                "script",
                "style",
                "template",
                "nav",
                "footer",
                "svg",
                "noscript",
                "textarea",
                "iframe",
                "title",
                "xmp",
                "math",
            }
        ):
            if tag not in _VOID:
                self.suppressed.append(tag)
            return
        if tag == "p":
            self.in_paragraph = True
        if tag in {"audio", "video"}:
            self.player = tag
            if a.get("src") or "controls" in a:
                self.formats.add(tag)
        elif self.player and tag == "source" and a.get("src"):
            self.formats.add(self.player)
        elif tag not in {"track", "source"}:
            self.player = None
        if tag == "pre":
            self.formats.add("preformatted")
        if (
            tag == "img"
            and (a.get("src") or a.get("srcset"))
            and a.get("alt", "").strip()
            and not re.search(r"\b(?:logo|icon|avatar|pixel)\b", a["alt"], re.I)
            and not any(a.get(k) in {"0", "1"} for k in ("width", "height"))
        ):
            self.formats.add("image")

    def handle_endtag(self, tag: str) -> None:
        if self.suppressed:
            if tag == self.suppressed[-1]:
                self.suppressed.pop()
        elif tag == self.player:
            self.player = None
        elif tag == "p":
            self.in_paragraph = False

    def handle_data(self, data: str) -> None:
        if self.in_paragraph and not self.suppressed:
            self.text_chars += len(data.strip())


def page_profile(html: str | None, observations: dict[str, Observation]) -> dict[str, Any] | None:
    """Supply only complete, unchallenged HTML from the page being described."""
    if not html or len(html) > 1_500_000 or "\ufffd" in html:
        return None
    parser = _Formats()
    if not parse_static_html(parser, html):
        return None
    if parser.text_chars >= 200:
        parser.formats.add("text")
    schema = observations.get("metadata.json_ld_types")
    types = {s.rsplit("/", 1)[-1] for s in schema.value} if schema and schema.value else set()
    lang = observations.get("metadata.html_language")
    return {
        "format": sorted(parser.formats),
        "schema_hint": sorted({_SCHEMA_HINTS[t] for t in types if t in _SCHEMA_HINTS}),
        "language": lang.value if lang else None,
    }
