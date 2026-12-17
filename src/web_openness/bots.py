"""Pinned external categories; no directory requests during collection."""

import json
import re
from importlib.resources import files

from pydantic import BaseModel, ConfigDict

from web_openness.catalogs import BotDirectory


class BotCatalog(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: str
    sources: list[dict[str, str]]
    tokens: dict[str, str]


CATALOG = BotCatalog.model_validate(
    json.loads(files("web_openness").joinpath("data/bots.json").read_text())
)
DIRECTORY = BotDirectory.model_validate_json(
    files("web_openness").joinpath("data/radar-bots.json").read_text()
)
DIRECTORY_TOKENS = DIRECTORY.token_index()
_PURPOSES = json.loads(files("web_openness").joinpath("data/operator-purposes.json").read_text())


def operator_purpose(token: str) -> dict[str, object] | None:
    """No operator-reviewed entry means unknown, not 'not used for AI'."""
    entry = _PURPOSES["tokens"].get(token.lower())
    if entry is None:
        return None
    operator, kind, uses = entry
    return {"kind": kind, "uses": uses, "source": _PURPOSES["sources"][operator]}


_POLICY_TOKENS = frozenset(
    token for token, (_, kind, _) in _PURPOSES["tokens"].items() if kind == "policy_only"
)
AI_AGENTS = (
    _POLICY_TOKENS
    | frozenset(
        token
        for token, category in CATALOG.tokens.items()
        if category.startswith("ai_") or category == "policy_token"
    )
    | frozenset(
        token
        for token, bot in DIRECTORY_TOKENS.items()
        if set(bot.categories) & {"AI_CRAWLER", "AI_ASSISTANT", "AI_SEARCH", "TRAINING"}
    )
)


def category(token: str) -> str:
    """A robots token is a declared name, not proof of a crawler's identity."""
    token = token.lower()
    if token == "*":
        return "wildcard"
    if token in _POLICY_TOKENS:
        return "policy_token"
    if token in CATALOG.tokens:
        return CATALOG.tokens[token]
    if bot := DIRECTORY_TOKENS.get(token):
        return bot.categories[0].lower() if len(bot.categories) == 1 else "multiple_or_unknown"
    return "unknown"


def parse_cloudflare_reference(markdown: str) -> dict[str, str]:
    """Extract the published token/category table; reject unfamiliar table shapes."""
    categories = {
        "AI Crawler": "ai_crawler",
        "AI Assistant": "ai_assistant",
        "AI Search": "ai_search",
        "Search Engine": "search_engine",
    }
    tokens = {}
    for line in markdown.splitlines():
        columns = [column.strip() for column in line.strip().split("|")[1:-1]]
        if len(columns) != 5 or not columns[4].startswith("`"):
            continue
        token = columns[4].strip("`").lower()
        if columns[2] not in categories or not re.fullmatch(r"[a-z0-9_.-]+", token):
            raise ValueError("unrecognized upstream bot row; review it manually")
        if token in tokens:
            raise ValueError(f"duplicate upstream token: {token}")
        tokens[token] = categories[columns[2]]
    if not tokens:
        raise ValueError("no upstream bot rows found")
    return dict(sorted(tokens.items()))
