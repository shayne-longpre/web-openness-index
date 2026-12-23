"""Explicit HTML stops served with HTTP 200, not inferred HTTP codes or access rules."""

import re
from html.parser import HTMLParser

from web_openness.meter_notice import _VOID, hidden_or_conditional
from web_openness.probes.provider_signals import challenge_actions
from web_openness.static_html import parse_static_html

# Entire messages, not keyword searches. Keep publisher text out of receipts.
_MISSING = re.compile(r"(?:error )?404(?: error)?\s*[-:\u2013\u2014]?\s*(?:page )?not found[.!]?")
_RETIRED = re.compile(
    r"(?:the|this) page(?: you(?:'re| are) looking for)? "
    r"(?:is no longer active|has been removed)[.!]?"
)
_OUTAGE = re.compile(
    r"(?:your request (?:cannot be accepted|cannot be processed)(?: at this time)?"
    r"|(?:this |the )?(?:site|service) is (?:temporarily )?unavailable)"
    r" due to (?:heavy traffic or )?(?:server |scheduled )?maintenance[.!] "
    r"please try (?:again )?(?:later|at a later time)[.!]?"
)
_IGNORE = {"script", "style", "svg", "template", "noscript", "textarea", "iframe", "nav", "footer"}
_QUOTED = {"article", "blockquote", "code", "pre", "q"}


def _text(parts):
    return " ".join("".join(parts).lower().replace("\u2019", "'").split())


class _Notice(HTMLParser):
    """Look for an actual response panel, not a quoted example or a hidden template."""

    def __init__(self):
        super().__init__()
        self.ignored = []
        self.title, self.body, self.blocks = [], [], []
        self.block = None
        self.in_body = self.in_title = self.script = self.slider = self.alert = False
        self.active_script = self.captcha_script = self.invalid = False

    def handle_starttag(self, tag, attrs):
        values = {k: v or "" for k, v in attrs}
        ignored = self.ignored or hidden_or_conditional(values)
        if not ignored and tag == "script":
            self.active_script = values.get("type", "").lower() in {
                "",
                "text/javascript",
                "application/javascript",
                "module",
            }
            self.script |= self.active_script and bool(values.get("src", "").strip())
        if ignored or tag in _IGNORE:
            if tag not in _VOID:
                self.ignored.append(tag)
            return
        if tag == "title":
            self.invalid |= bool(self.title) or self.in_title or self.in_body
            self.in_title = True
        if tag == "body":
            self.in_body = True
        if not self.in_body:
            return
        self.invalid |= tag in _QUOTED
        self.alert |= values.get("role") == "alert"
        self.slider |= tag == "input" and values.get("type") == "range" and "disabled" not in values
        if tag in {"p", "h1"}:
            self.block = (tag, [])
            self.blocks.append(self.block)
        if tag == "br":
            self.handle_data(" ")

    def handle_endtag(self, tag):
        if tag == "script":
            self.active_script = False
        if self.ignored:
            if tag == self.ignored[-1]:
                self.ignored.pop()
        elif tag == "title":
            self.in_title = False
        elif tag == "body":
            self.in_body = False
        elif self.block and self.block[0] == tag:
            self.block = None

    def handle_data(self, data):
        if self.active_script and data.strip():
            self.script = True
            self.captcha_script |= "captcha" in data.lower()
        if self.ignored:
            return
        if self.in_title:
            self.title.append(data)
        if self.in_body:
            self.body.append(data)
            if self.block:
                self.block[1].append(data)

    def outcome(self, rules):
        title, body = _text(self.title), _text(self.body)
        if self.invalid or not title or not body or len(body) > 1500:
            return None
        if self.script and len(body) < 500:
            if title == "client challenge" and self.alert and "browser" in body:
                return "html_challenge"
            if title == "captcha" and self.slider and self.captcha_script:
                return "html_captcha"
        if not rules:
            return None
        # Only for a rules URL. These notices neither prove that robots.txt is
        # missing nor grant permission to request the landing page.
        if title == body and _MISSING.fullmatch(body):
            return "html_not_found"
        heads = [i for i, (tag, _) in enumerate(self.blocks) if tag == "h1"]
        if len(heads) != 1:
            return None
        i = heads[0]
        heading = _text(self.blocks[i][1])
        paragraphs = [_text(parts) for _, parts in self.blocks[i + 1 : i + 3]]
        if not heading or heading not in title or not paragraphs:
            return None
        if _RETIRED.fullmatch(paragraphs[0]):
            return "html_retired"
        if any(_OUTAGE.fullmatch(p) for p in paragraphs):
            return "html_unavailable"
        return None


def notice(response, *, rules):
    mime = response.headers.get("content-type", "").partition(";")[0].strip().lower()
    if (
        response.status_code != 200
        or response.error
        or response.truncated
        or challenge_actions(response) != []
        or mime not in {"text/html", "application/xhtml+xml"}
        or not (text := response.decoded_text())
    ):
        return None
    parser = _Notice()
    if parse_static_html(parser, text):
        return parser.outcome(rules)
    return None
