"""Count WebMCP name cues without saving names, invoking tools or inferring permissions."""

import re
from collections import Counter
from collections.abc import Iterable

from web_openness.agent_access import read_declarations
from web_openness.client import FetchResult

_VERBS = {
    "read": "read get list fetch retrieve view show download",
    "search": "search find lookup discover",
    "ask": "ask answer chat",
    "action": (
        "add book buy cancel change checkout confirm create delete edit pay post publish "
        "purchase register remove reserve save send set submit subscribe toggle update upload write"
    ),
}
_INTENTS = {verb: intent for intent, verbs in _VERBS.items() for verb in verbs.split()}
_BOUNDARY = re.compile(r"[_ .-]+|(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])")


def _intent(name: str) -> str:
    """Use only a leading English verb. Ambiguous, mixed and opaque names stay unknown."""
    if len(name) > 128 or not re.fullmatch(r"[a-zA-Z][a-zA-Z0-9_ .-]*", name):
        return "unknown"
    words = [word.lower() for word in _BOUNDARY.split(name)]
    if any(word in {"and", "or", "then"} for word in words):
        return "unknown"
    # Submitting a search is different from saving, deleting or subscribing to one.
    if words[0] in {"submit", "run", "perform"} and words[-1] == "search":
        if not any(word in _INTENTS for word in words[1:-1]):
            return "search"
        return "unknown"
    if any(word in _INTENTS for word in words[1:]):
        return "unknown"
    return _INTENTS.get(words[0], "unknown")


def tool_capabilities(names: Iterable[str]) -> dict[str, int]:
    """Count observed declarations, not distinct or currently available tools."""
    return dict(Counter(_intent(name) for name in names))


def agent_capabilities(
    html: str,
    headers: dict[str, str],
    *,
    source: FetchResult | None = None,
    max_chars: int = 4_000_000,
) -> dict[str, object]:
    """Inspect a bounded pilot page and its headers once. A link alone is not a tool."""
    page = read_declarations(html, headers, max_chars=max_chars, source=source)
    return {
        **page.summary(),
        "html_incomplete": page.html_incomplete,
        "form_capabilities": tool_capabilities(page.form_names),
        "webmcp_reference": page.webmcp_reference,
    }
