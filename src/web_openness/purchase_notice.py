"""Recognize an explicit price to read one work, not a subscription price or a tip."""

import re

_WORK = r"(?:article|story|post|chapter|report)"
_PRICE = r"(?:[$£€]\s*\d+(?:\.\d{1,2})?|\d+(?:\.\d{1,2})?\s*(?:¢|cents?))"
_NOTICE = re.compile(
    rf"(?:this (?:{_WORK} costs|is (?:an? )?(?:real )?paywalled {_WORK}[.!] it costs)"
    rf" (?:just )?({_PRICE}) to (?:read|unlock)|"
    rf"(?:read the rest|continue reading|(?:unlock|purchase|buy) this {_WORK}) for "
    rf"({_PRICE})(?: USD)?|pay ({_PRICE}) to "
    rf"(?:read the rest|continue reading|unlock this {_WORK}))"
    r"[.!]?",
    re.I,
)
_BUTTON = re.compile(
    rf"unlock(?: (?:the rest|this {_WORK}))?[ ·:\u2013-]+(?:for )?({_PRICE})", re.I
)
_BLOCKS = {"p", "button", "a", "h2", "h3", "h4"}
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


class PurchaseNotice:
    """Bound text to one notice/control and keep inline markup from breaking the price."""

    def __init__(self) -> None:
        self._notice = False
        self._article_button = False
        self._articles = self._article_depth = 0
        self._block = ""
        self._text = ""
        self._suppressed: list[str] = []

    @property
    def found(self) -> bool:
        return self._notice or (self._articles == 1 and self._article_button)

    def start(self, tag: str, attrs: dict[str, str]) -> None:
        if tag in _VOID:
            return
        if (
            tag in {"q", "blockquote", "nav", "footer"}
            or (tag == "a" and attrs.get("href", "") and not attrs["href"].startswith("#"))
            or "hidden" in attrs
            or "inert" in attrs
            or attrs.get("aria-hidden", "").lower() == "true"
            or (self._suppressed and self._suppressed[-1] == tag)
        ):
            self._suppressed.append(tag)
        if tag == "article" and not self._suppressed:
            self._articles += 1
            self._article_depth += 1
        if not self._suppressed and tag in _BLOCKS:
            self._block, self._text = tag, ""

    def text(self, chunk: str) -> None:
        if self._block and not self._suppressed:
            self._text += chunk[: 513 - len(self._text)]

    def end(self, tag: str) -> None:
        if self._suppressed:
            if self._suppressed[-1] == tag:
                self._suppressed.pop()
            return
        if tag == "article":
            self._article_depth = max(0, self._article_depth - 1)
        if tag != self._block:
            return
        text = " ".join(self._text.split())
        if len(self._text) <= 512:
            match = _NOTICE.fullmatch(text)
            if match:
                self._notice |= _positive_price(match)
            elif tag == "button" and self._article_depth:
                match = _BUTTON.fullmatch(text)
                if match:
                    self._article_button |= _positive_price(match)
        self._block, self._text = "", ""


def _positive_price(match: re.Match[str]) -> bool:
    return any(c in "123456789" for price in match.groups() if price for c in price)
