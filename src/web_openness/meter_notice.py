"""A free-article allowance has run out AND this same notice offers paid access."""

import re
from dataclasses import dataclass

MARKER = "text:exhausted-meter-paid-offer"
_PERIOD = r"(?:(?:daily|weekly|monthly|annual) )?"
_WORK = r"(?:article|story|post)"
_WORKS = r"(?:articles|stories|posts)"
_NOTICE = re.compile(
    rf"you(?:['\u2019]ve| have) reached your (?:{_PERIOD}(?:free )?{_WORK} limit|"
    rf"limit of (?:\d+ )?free {_PERIOD}{_WORKS})(?: (?:for )?this (?:week|month|year))?[.!]?"
    rf"|you have (?:0|zero|no) free {_WORKS} (?:left|remaining)[.!]?",
    re.I,
)
_OFFER = re.compile(
    r"(?:subscribe(?: now| for unlimited (?:digital )?access)?|"
    r"go unlimited|join us|get digital only|start (?:a|your) subscription)[.!]?",
    re.I,
)
_AMOUNT = r"[€£$](?:[1-9]\d{0,4}(?:\.\d{1,2})?|0\.(?:0[1-9]|[1-9]\d?))"
# A term price may be an introductory amount in cents. Keep this separate
# from billing disclosures; a zero-cent authorization is not a purchase price.
_TERM_AMOUNT = rf"(?:only )?(?:{_AMOUNT}|[1-9][0-9]?¢)"
_PRICE = re.compile(
    rf"{_TERM_AMOUNT} (?:for [1-9]\d* (?:weeks?|months?|years?)|per (?:month|year)|"
    rf"for the first [1-9]\d* months? renews at {_AMOUNT}/mo)[!.]?",
    re.I,
)
_TRIAL = r"(?:the |your |a )?(?:free )?trial"
_BILLING_TIME = (
    rf"(?:[1-9]\d{{0,2}} (?:days?|weeks?|months?) (?:from|after) (?:sign[- ]?up|registration)"
    rf"|(?:when|after) {_TRIAL} (?:ends|expires)|at the end of {_TRIAL})"
)
# Full billing disclosures only. An FAQ can mention precisely the same words inside
# a negative or hypothetical sentence. Zero-dollar authorizations are not prices.
_BILLING = re.compile(
    rf"(?:\*?\s*(?:a )?(?:credit|debit|payment) card (?:is )?required "
    rf"(?:to (?:begin|start)|for) {_TRIAL}\.\s+)?"
    rf"(?:after {_TRIAL}(?: ends)?,? your card will be charged(?: {_AMOUNT})?|"
    rf"your card will be charged (?:{_AMOUNT}(?: {_BILLING_TIME})?|{_BILLING_TIME}))"
    rf"(?:\.\s+you will receive an email (?:notification|reminder) "
    rf"(?:[a-z]+(?: \(\d{{1,3}}\))?|\d{{1,3}}) days? before {_TRIAL}(?: period)? ends)?\.?",
    re.I,
)
_REMAINING = re.compile(
    r"you have (?:[1-9]\d*|one|two|three) free (?:articles?|story|stories|posts?) "
    r"(?:left|remaining)[.!]?",
    re.I,
)
_ALTERNATIVE = re.compile(
    r"(?:register|sign up|create (?:a |your )?(?:free |guest )?account|registration)"
    r"(?:\s+\w+){0,6}\s+(?:free|continue reading|keep reading|more articles)\b"
    r"|\b(?:register for free|free registration|free account|(?:[1-9]\d*|one|two|three)"
    r" free (?:articles?|stories|posts?) (?:left|remaining))\b",
    re.I,
)
_PANELS = {"div", "section", "aside", "dialog"}
_BOUNDARIES = {"article", "aside", "main", "section", "dialog"}
_BLOCKS = {"h1", "h2", "h3", "h4", "h5", "p", "button", "a"}
_SUPPRESS = {
    "blockquote",
    "code",
    "figcaption",
    "figure",
    "footer",
    "head",
    "nav",
    "noscript",
    "pre",
    "q",
    "script",
    "style",
    "svg",
    "template",
    "textarea",
}
_VOID = {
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
}
_HIDDEN = re.compile(r"(?:^|;)\s*(?:display\s*:\s*none|visibility\s*:\s*hidden)\b", re.I)


@dataclass(slots=True)
class _Node:
    tag: str
    suppressed: bool
    start_chars: int
    block: str = ""
    exhausted: bool = False
    paid: bool = False
    offer: bool = False
    alternative: bool = False
    blocks: int = 0


class MeterNotice:
    """Join completed blocks in a small, closed notice panel; never join across sections."""

    def __init__(self) -> None:
        self.stack: list[_Node] = []
        self._matched = False
        self._remaining = False
        self._chars = 0
        self.disabled = False

    @property
    def found(self) -> bool:
        # A page can contain several alternative client-side presentations at once.
        # Without a render, apparently active but contradictory counters are ambiguous.
        return self._matched and not self._remaining and not self.disabled

    def start(self, tag: str, attrs: dict[str, str]) -> None:
        if self.disabled or tag in _VOID:
            return
        if len(self.stack) >= 96:
            self.disabled = True
            return
        suppressed = bool(self.stack and self.stack[-1].suppressed) or (
            tag in _SUPPRESS
            or (tag in {"dialog", "details"} and "open" not in attrs)
            or "hidden" in attrs
            or "inert" in attrs
            or attrs.get("aria-hidden", "").casefold() == "true"
            or _HIDDEN.search(attrs.get("style", "")) is not None
        )
        self.stack.append(_Node(tag, suppressed, self._chars))

    def data(self, value: str) -> None:
        self._chars += len(value)
        if self.disabled or not self.stack or self.stack[-1].suppressed:
            return
        for item in reversed(self.stack):
            if item.tag in _BLOCKS:
                item.block += value[: 257 - len(item.block)]
                break
            if item.tag in _PANELS | _BOUNDARIES:
                break

    def end(self, tag: str) -> None:
        if self.disabled or tag in _VOID:
            return
        # Drop unclosed descendants; they cannot become finished notices or offers.
        index = next(
            (i for i in range(len(self.stack) - 1, -1, -1) if self.stack[i].tag == tag), -1
        )
        if index < 0:
            return
        item = self.stack[index]
        malformed = index != len(self.stack) - 1
        del self.stack[index:]
        if item.suppressed or malformed:
            return
        if tag in _PANELS:
            self._matched |= (
                item.exhausted
                and item.paid
                and item.offer
                and not item.alternative
                and item.blocks <= 32
                and self._chars - item.start_chars <= 3000
            )
        if tag not in _BLOCKS:
            return
        text = " ".join(item.block.split())
        self._remaining |= len(item.block) <= 256 and _REMAINING.fullmatch(text) is not None
        is_notice = len(item.block) <= 256 and _NOTICE.fullmatch(text) is not None
        is_paid = (
            len(item.block) <= 256
            and (_PRICE.fullmatch(text) or _BILLING.fullmatch(text)) is not None
        )
        has_offer = len(item.block) <= 256 and _OFFER.fullmatch(text) is not None
        alternative = _ALTERNATIVE.search(text) is not None
        nearest = True
        for panel in reversed(self.stack):
            if panel.tag in _PANELS:
                panel.blocks += 1
                panel.exhausted |= is_notice and nearest
                panel.paid |= is_paid
                panel.offer |= has_offer
                panel.alternative |= alternative
                nearest = False
            if panel.tag in _BOUNDARIES:
                break
