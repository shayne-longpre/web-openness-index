"""Consistent handling of malformed declarations across HTMLParser releases."""

import re
from html.parser import HTMLParser

# Older parsers assert on unknown marked sections; newer ones silently skip them.
_UNSUPPORTED = re.compile(r"<!\[(?!(?:cdata|rcdata|include|ignore|temp|if|else|endif)\b)", re.I)


def parse_static_html(parser: HTMLParser, html: str) -> bool:
    if _UNSUPPORTED.search(html):
        return False
    try:
        parser.feed(html)
        parser.close()
    except AssertionError:
        return False
    return True
