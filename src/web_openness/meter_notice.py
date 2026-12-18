"""Read access notices in bounded HTML panels, without inferring a visitor's entitlement."""

import re
from dataclasses import dataclass
from urllib.parse import urlsplit

MARKER = "text:exhausted-meter-paid-offer"
UNKNOWN_BRANCH = "\ufffc"  # An AMP entitlement branch is unknown text, not the empty string.
_PERIOD = r"(?:(?:daily|weekly|monthly|annual) )?"
_WORK = r"(?:article|story|post)"
_WORKS = r"(?:articles|stories|posts)"
_SUBSCRIPTION = re.compile(
    r"(?:this is a preview of subscription content"
    r"(?:, (?:(?:log|sign) in (?:via (?:an|your) institution )?)?to check access)?"
    rf"|subscribe(?: today)? to (?:continue reading(?: this {_WORK})?|read the full {_WORK}))[.!]?",
    re.I,
)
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
# An instruction to purchase access to this work is evidence even when the price
# is in a different panel. Do not borrow that price or infer a reader's balance.
_PURCHASE_ACCESS = re.compile(
    rf"to (?:read|unlock) this {_WORK}"
    r"(?: and (?:gain|get) (?:unlimited |full )?access to [^.!?;]{1,160})?, "
    r"(?:purchase|buy) (?:a|an) (?:all[- ]access pass|day pass|subscription|membership)[.!]?",
    re.I,
)
_MEMBERSHIP = re.compile(
    rf"(?:become a member|subscribe) to (?:unlock|read) the rest of this {_WORK}"
    r"(?: and (?:our|the|all) [\w -]{1,90})?[.!]?",
    re.I,
)
_UNLOCK = re.compile(rf"(?:unlock|read) this {_WORK}[.!]?", re.I)
_COST = re.compile(
    r"(?:keep|continue) reading for less than (?:a |the price of a )"
    r"(?!(?:second|minute|day|week|month|year)\b)[\w -]{1,40}[.!]?",
    re.I,
)
_AMOUNT = r"[€£$](?:[1-9]\d{0,4}(?:\.\d{1,2})?|0\.(?:0[1-9]|[1-9]\d?))"
_RECURRING = rf"{_AMOUNT}\s*/\s*(?:month|year)"
_PLAN_PRICE = re.compile(rf"{_RECURRING}(?: or {_RECURRING})?", re.I)
_PLAN_NAME = re.compile(r"subscribe to (.{1,80}) for full access[.!]?", re.I)
_PLAN_COVERAGE = re.compile(r"with (.{1,80}) you get access to the subscriber-only", re.I)
_POST = "wp-block-post-content"
_PANEL = "passport-marketing-page"
_LOGGED_OUT = "wp-block-passport-logged-out-view"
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
    r"|\b(?:(?:register|subscribe|read) for free"
    r"|free (?:registration|account|membership|subscription)"
    r"|no payment (?:is )?required|(?:[1-9]\d*|one|two|three)"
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
    "iframe",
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
_AMP_CONDITIONAL = {
    "amp-access",
    "amp-access-hide",
    "subscriptions-display",
    "subscriptions-section",
}
_GHOST_PARTS = {
    "body": ("post-template",),
    "article": ("single-post", "post-section"),
    "div": ("gh-content", "post-content", "members-cta"),
    "section": ("gh-cta",),
    **dict.fromkeys(("h2", "h3", "h4"), ("gh-cta-title",)),
}
_GHOST_PATH = ["post-template", "main", "single-post", "gh-content", "gh-cta"]
_MEMBERS_PATH = ["post-template", "main", "post-section", "post-content", "members-cta"]
_POST_PARTS = {"single-post", "post-section"}


def hidden_or_conditional(attrs: dict[str, str]) -> bool:
    return (
        "hidden" in attrs
        or "inert" in attrs
        or attrs.get("aria-hidden", "").casefold() == "true"
        or _HIDDEN.search(attrs.get("style", "")) is not None
        or not _AMP_CONDITIONAL.isdisjoint(attrs)
    )


@dataclass(slots=True)
class _Node:
    tag: str
    suppressed: bool
    start_chars: int
    block: str = ""
    exhausted: bool = False
    paid: bool = False
    offer: bool = False
    purchase_access: bool = False
    membership: bool = False
    unlock: bool = False
    cost: bool = False
    alternative: bool = False
    blocks: int = 0
    ghost_part: str = ""
    ghost_heading: str = ""
    wp_part: str = ""
    plan: str = ""
    plan_price: bool = False
    category_href: str = ""


class MeterNotice:
    """Join completed blocks in a small, closed notice panel; never join across sections."""

    def __init__(self) -> None:
        self.stack: list[_Node] = []
        self._matched = False
        self.subscription_notice = False
        self.promotion_markers: set[str] = set()
        self._remaining = False
        self._chars = 0
        self.disabled = False
        self._ghost_articles = 0
        self._ghost_heading = ""
        self._categories: set[str] = set()
        self._paid_category = ""

    def paid_category(self, page_url: str) -> bool:
        """A paid plan explicitly names this post's category, not merely the publication."""
        if self.disabled or not self._paid_category:
            return False
        try:
            link, page = urlsplit(self._paid_category), urlsplit(page_url)
        except ValueError:
            return False
        return (
            (link.scheme, link.netloc) == (page.scheme, page.netloc)
            and not link.query
            and not link.fragment
            and link.path.removesuffix("/") in self._categories
        )

    @property
    def accepts_notice(self) -> bool:
        """This branch can supply static offer text, independently of any entitlement check."""
        return not self.disabled and not (self.stack and self.stack[-1].suppressed)

    @property
    def selected_ghost_heading(self) -> str:
        """A completed gate in one main post, not a card for a neighboring article."""
        return self._ghost_heading if self._ghost_articles == 1 and not self.disabled else ""

    @property
    def found(self) -> bool:
        # A page can contain several alternative client-side presentations at once.
        # Without a render, apparently active but contradictory counters are ambiguous.
        return self._matched and not self._remaining and not self.disabled

    def start(self, tag: str, attrs: dict[str, str]) -> bool:
        """Return true at the start of an unresolved branch in otherwise eligible content."""
        if self.disabled or tag in _VOID:
            return False
        if len(self.stack) >= 96:
            self.disabled = True
            return False
        starts_condition = self.accepts_notice and not _AMP_CONDITIONAL.isdisjoint(attrs)
        if starts_condition:
            self.data(UNKNOWN_BRANCH)
        suppressed = bool(self.stack and self.stack[-1].suppressed) or (
            tag in _SUPPRESS
            or (tag in {"dialog", "details"} and "open" not in attrs)
            or hidden_or_conditional(attrs)
        )
        css = [] if suppressed else attrs.get("class", "").split()
        part = next((p for p in _GHOST_PARTS.get(tag, ()) if p in css), "")
        self._ghost_articles += part in _POST_PARTS
        item = _Node(tag, suppressed, self._chars, ghost_part=part)
        if tag == "body" and "single-post" in css:
            self._categories = {
                "/category/" + c.removeprefix("category-")
                for c in css
                if re.fullmatch(r"category-[a-z0-9][a-z0-9-]{0,100}", c)
            }
        if self._categories and not suppressed:
            if tag == "div":
                parts = {_POST, _PANEL, _LOGGED_OUT}
                item.wp_part = next((c for c in css if c in parts), "")
            elif tag == "a":
                item.category_href = attrs.get("href", "")[:4097]
        self.stack.append(item)
        return starts_condition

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
        if self._categories:
            self._record_category_offer(item)
        if (
            tag in {"h2", "h3", "h4"}
            and len(item.block) <= 256
            and self.stack
            and (item.ghost_part == "gh-cta-title" or self.stack[-1].ghost_part == "members-cta")
        ):
            path = [
                p.ghost_part or p.tag
                for p in self.stack
                if p.ghost_part
                or p.tag in {"article", "main", "aside", "header", "dialog", "details", "math"}
            ]
            if path in (_GHOST_PATH, _MEMBERS_PATH) and self.stack[-1].ghost_part == path[-1]:
                self.stack[-1].ghost_heading = " ".join(item.block.split())
        elif item.ghost_part in {"gh-cta", "members-cta"} and item.ghost_heading:
            # The full path was validated when the heading closed.
            for parent in reversed(self.stack):
                if parent.ghost_part in _POST_PARTS:
                    parent.ghost_heading = item.ghost_heading
                    break
        elif item.ghost_part in _POST_PARTS and item.ghost_heading:
            self._ghost_heading = item.ghost_heading
        if (
            tag in _PANELS
            and not item.alternative
            and item.blocks <= 32
            and self._chars - item.start_chars <= 3000
        ):
            self._matched |= item.exhausted and item.paid and item.offer
            if item.exhausted and item.purchase_access:
                self.promotion_markers.add("text:meter-purchase-prompt")
            if item.membership and item.unlock and (item.cost or item.paid):
                self.promotion_markers.add("text:membership-offer")
        if tag not in _BLOCKS:
            return
        text = " ".join(item.block.split())
        complete = len(item.block) <= 256
        # A link inside “Do not <a>subscribe to continue reading</a>” is not a
        # standalone CTA. Keep the link's text in its containing paragraph.
        containing_block = None
        if tag == "a":
            for ancestor in reversed(self.stack):
                if ancestor.tag in _PANELS or ancestor.tag in _BOUNDARIES:
                    break
                if ancestor.tag in _BLOCKS:
                    containing_block = ancestor
                    break
        if containing_block:
            containing_block.block += item.block[: 257 - len(containing_block.block)]
        elif complete:
            self.subscription_notice |= _SUBSCRIPTION.fullmatch(text) is not None
        self._remaining |= complete and _REMAINING.fullmatch(text) is not None
        is_notice = complete and _NOTICE.fullmatch(text) is not None
        is_paid = complete and (_PRICE.fullmatch(text) or _BILLING.fullmatch(text)) is not None
        has_offer = complete and _OFFER.fullmatch(text) is not None
        purchase = complete and _PURCHASE_ACCESS.fullmatch(text) is not None
        membership = complete and _MEMBERSHIP.fullmatch(text) is not None
        unlock = complete and tag in {"a", "button"} and _UNLOCK.fullmatch(text) is not None
        cost = complete and _COST.fullmatch(text) is not None
        alternative = _ALTERNATIVE.search(text) is not None
        nearest = True
        for panel in reversed(self.stack):
            if panel.tag in _PANELS:
                panel.blocks += 1
                panel.exhausted |= is_notice and nearest
                panel.paid |= is_paid
                panel.offer |= has_offer
                panel.purchase_access |= purchase and nearest
                panel.membership |= membership and nearest
                panel.unlock |= unlock and nearest
                panel.cost |= cost and nearest
                panel.alternative |= alternative
                nearest = False
            if panel.tag in _BOUNDARIES:
                break

    def _record_category_offer(self, item: _Node) -> None:
        # Join a named, priced logged-out offer to its adjacent subscriber-only
        # category link only within a single closed post-content marketing panel.
        if item.tag not in {"p", "a"} and not item.wp_part:
            return
        ancestors = [n for n in self.stack if n.wp_part]
        roles = [n.wp_part for n in ancestors]
        if not roles and item.wp_part == _POST and item.category_href:
            self._paid_category = item.category_href
        elif roles == [_POST] and item.wp_part == _PANEL:
            if item.plan and item.category_href and not item.alternative:
                ancestors[-1].category_href = item.category_href
        elif roles == [_POST, _PANEL]:
            panel = ancestors[-1]
            if item.wp_part == _LOGGED_OUT and item.plan_price:
                panel.plan = item.plan
            if item.tag == "a" and item.block.strip() and self.stack[-1].tag == "p":
                text = " ".join(self.stack[-1].block.split())
                match = _PLAN_COVERAGE.fullmatch(text)
                if match and match[1].casefold() == panel.plan and len(item.category_href) <= 4096:
                    panel.category_href = item.category_href
        elif roles == [_POST, _PANEL, _LOGGED_OUT] and item.tag == "p":
            text = " ".join(item.block.split())
            if match := _PLAN_NAME.fullmatch(text):
                ancestors[-1].plan = match[1].casefold()
            ancestors[-1].plan_price |= _PLAN_PRICE.fullmatch(text) is not None
