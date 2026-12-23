"""What does an HTML receipt contain? No rendering, navigation or text export."""

import re
from html.parser import HTMLParser

from web_openness.meter_notice import _VOID, hidden_or_conditional
from web_openness.probes.metadata import MetadataHTMLParser
from web_openness.static_html import parse_static_html

if __package__:
    from .replay_static_pilot import SavedVisit, disposition
else:
    from replay_static_pilot import SavedVisit, disposition

_MIN_TEXT = 50  # Letters and digits, not bytes or words.
_INERT = {"svg", "template", "iframe"}
_LOCATION = re.compile(
    r"""(?:window\.)?location(?:\.href)?\s*=\s*(["'])(?:https?://[^"'\s]+|/[^"'\s]*)\1\s*;?"""
)


def is_interstitial(html: str) -> bool:
    """Conservative follow-up veto, not attribution to a provider or proof of a block."""
    parser = MetadataHTMLParser()
    if not parse_static_html(parser, html[:65536]):
        return True
    title = " ".join((parser.title or "").casefold().split()).rstrip(".…!")
    return title in {
        "captcha",
        "client challenge",
        "just a moment",
        "access denied",
        "403 forbidden",
        "access to this page has been denied",
        "verify you are human",
        "are you a robot?",
        "checking your browser",
        "security check",
        "attention required | cloudflare",
        "attention required! | cloudflare",
    }


class _Source(HTMLParser):
    CDATA_CONTENT_ELEMENTS = (*HTMLParser.CDATA_CONTENT_ELEMENTS, "noscript", "title", "textarea")

    def __init__(self):
        super().__init__()
        self.ignored = []
        self.chars = self.hidden_chars = 0
        self.script = self.inline = self.redirect = False

    def handle_starttag(self, tag, attrs):
        values = {k: v or "" for k, v in reversed(attrs)}
        if self.ignored or hidden_or_conditional(values) or tag in _INERT:
            if tag not in _VOID:
                self.ignored.append(tag)
            return
        if tag == "meta" and values.get("http-equiv", "").strip().lower() == "refresh":
            self.redirect |= bool(
                re.fullmatch(
                    r"""\s*0\s*;\s*url\s*=\s*["']?(?:https?://\S+|/.*)""",
                    values.get("content", ""),
                    re.I,
                )
            )
        if tag == "script":
            mime = values.get("type", "").partition(";")[0].strip().lower()
            if mime in {"", "text/javascript", "application/javascript", "module"}:
                self.script |= bool(values.get("src", "").strip())
                self.inline = "src" not in values
        if tag in self.CDATA_CONTENT_ELEMENTS:
            self.ignored.append(tag)

    def handle_endtag(self, tag):
        # Closing a foreign SVG subtree also closes any unfinished paths or groups.
        # Never pop an enclosing hidden container or a surrounding SVG.
        if tag == "svg" and "svg" in self.ignored:
            while self.ignored[-1] != "svg":
                self.ignored.pop()
        if self.ignored and tag == self.ignored[-1]:
            self.ignored.pop()
        if tag == "script":
            self.inline = False

    def handle_data(self, data):
        if self.inline:
            # Only the complete, unconditional statement, not a string or conditional.
            self.script |= bool(data.strip())
            self.redirect |= bool(_LOCATION.fullmatch(data.strip()))
        elif not self.ignored and self.chars < _MIN_TEXT:
            self.chars += sum(c.isalnum() for c in data)
        elif (
            self.ignored
            and self.hidden_chars < _MIN_TEXT
            and self.ignored[0] not in _INERT
            and self.ignored[-1] not in self.CDATA_CONTENT_ELEMENTS
        ):
            self.hidden_chars += sum(c.isalnum() for c in data)


async def page_quality(receipt):
    return source_quality(await SavedVisit([receipt]).get(receipt["url"]))


def source_quality(response):
    """Describe verified source text, not whether the page is readable, free or functional."""
    if disposition(response) != "html" or response.requested_url.endswith("/robots.txt"):
        return "unknown"
    html = response.text
    if html.strip().lower() in {"success", "ok"}:
        return "bare_acknowledgment"
    source = _Source()
    if not parse_static_html(source, html):
        return "unknown"
    if source.chars >= _MIN_TEXT:
        return "static_text"
    if source.ignored or source.hidden_chars >= _MIN_TEXT:
        return "unknown"
    if not source.chars:
        if source.redirect:
            return "client_redirect"
        if source.script:
            return "script_shell"
    return "sparse"
