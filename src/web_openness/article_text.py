"""Transient paragraph fingerprints. A main landmark is not an article label."""

import hashlib
from html.parser import HTMLParser

MAX_DOCUMENT_CHARS = 500_000

# HTMLParser reports only explicit end tags. Browsers also end a paragraph
# before these blocks, so their text must not leak into the preceding <p>.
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


class _Paragraphs(HTMLParser):
    def __init__(self, region: str) -> None:
        super().__init__()
        self.region = region
        self.has_article = False
        self.works: list[list[list[str]]] = []
        self.headlined: set[int] = set()
        self.nested = False
        self.in_article = False
        self.in_paragraph = False
        self.excluded: list[str] = []
        self.has_declarative_shadow = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in _P_BREAKS and not self.excluded:
            self.in_paragraph = False
        if tag == "template" and self.in_article and "shadowrootmode" in dict(attrs):
            # A browser may consume this source tree before serializing its DOM. Do
            # not call that a change until both sides can resolve its slots equally.
            self.has_declarative_shadow = True
        if tag in {"script", "style", "template", "noscript", "nav", "aside", "footer", "header"}:
            self.excluded.append(tag)
        if tag == "h1" and self.in_article and all(t == "header" for t in self.excluded):
            self.headlined.add(len(self.works) - 1)
        if self.excluded:
            return
        if tag == "article":
            self.has_article = True
        if tag == self.region:
            self.nested |= self.in_article
            self.works.append([])
            self.in_article = True
        if tag == "p" and self.in_article:
            self.in_paragraph = True
            self.works[-1].append([])
        if tag == "br" and self.in_paragraph:
            self.works[-1][-1].append(" ")

    def handle_endtag(self, tag: str) -> None:
        if self.excluded:
            if tag == self.excluded[-1]:
                self.excluded.pop()
        elif tag in {self.region, "p"}:
            self.in_paragraph = False
            if tag == self.region:
                self.in_article = False

    def handle_data(self, data: str) -> None:
        if self.in_paragraph and not self.excluded:
            self.works[-1][-1].append(data)


def article_fingerprint(html: str) -> str | None:
    return _fingerprint(html, "article")


def main_fingerprint(html: str) -> str | None:
    return _fingerprint(html, "main")


def _fingerprint(html: str, region: str, *, max_chars: int = MAX_DOCUMENT_CHARS) -> str | None:
    if len(html) > max_chars or f"<{region}" not in html.lower():
        return None
    parser = _Paragraphs(region)
    parser.feed(html)
    parser.close()
    if (
        not parser.works
        or parser.nested
        or parser.in_article
        or parser.excluded
        or parser.has_declarative_shadow
        or (region == "main" and (len(parser.works) != 1 or parser.has_article))
    ):
        return None
    if len(parser.works) > 1 and len(parser.headlined) != 1:
        return None
    work = parser.works[next(iter(parser.headlined), 0)]
    paragraphs = [" ".join("".join(parts).split()) for parts in work]
    text = "\n".join(filter(None, paragraphs))
    # The browser may honor an in-page charset when the HTTP decoder did not.
    if not text or "\ufffd" in text:
        return None
    return hashlib.sha256(text.encode()).hexdigest()
