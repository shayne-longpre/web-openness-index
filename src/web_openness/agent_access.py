"""Only declarations in the returned page. No scripts, tool calls or link requests."""

import re
from collections.abc import Iterator
from html.parser import HTMLParser
from urllib.parse import urlsplit
from urllib.request import parse_http_list

from web_openness.client import MAX_STORED_HEADER_CHARS

_LINK_TARGET = re.compile(r'\s*<([^<>"\s]+)>\s*')
_LINK_PARAM = re.compile(r';\s*([\w.-]+)\s*(?:=\s*(?:"((?:[^"\\]|\\.)*)"|([^\s;,"]+))\s*)?')


def link_relations(header: str) -> Iterator[tuple[str, dict[str, str]]]:
    """RFC 8288 subset. Commas in targets and quoted parameters are not separators."""
    pos = 0
    while pos < len(header):
        target = _LINK_TARGET.match(header, pos)
        if not target:
            raise ValueError("malformed Link target")
        pos = target.end()
        params: dict[str, str] = {}
        while param := _LINK_PARAM.match(header, pos):
            pos = param.end()
            params.setdefault(param[1].lower(), param[2] or param[3] or "")
        if pos < len(header) and header[pos] != ",":
            raise ValueError("malformed Link parameter")
        if "anchor" not in params:
            yield target[1], params
        pos += 1


_RELS = {
    "ard": "agent_manifest",
    "ai-catalog": "ai_catalog",
    "agent-skills": "skills_index",
    "agent-card": "agent_card",
    "mcp-server-card": "mcp_descriptor",
    "llms-txt": "llms_guide",
    "llms-full-txt": "llms_bundle",
    "api-catalog": "api_catalog",
    "auth-md": "auth_guide",
    "oauth-protected-resource": "oauth_resource",
}
_PATHS = {
    "ard.json": "agent_manifest",
    "ai-catalog.json": "ai_catalog",
    "agent-skills/index.json": "skills_index",
    "skills/index.json": "skills_index",
    "api-catalog": "api_catalog",
    "agent-card.json": "agent_card",
    "agent.json": "agent_card",
    "mcp.json": "mcp_descriptor",
    "mcp/server-card.json": "mcp_descriptor",
    "mcp-server-card.json": "mcp_descriptor",
    "ucp": "ucp_profile",
}
_GUIDES = {"/llms.txt": "llms_guide", "/llms-full.txt": "llms_bundle"}
_RESOURCE_RELS = {"preload", "canonical", "icon", "stylesheet", "prefetch", "modulepreload"}


def _usable(href: str, *, secure: bool = False) -> bool:
    if (
        not href
        or href.startswith("#")
        or any(c.isspace() or ord(c) < 32 or c in '<>"\\' for c in href)
    ):
        return False
    try:
        url = urlsplit(href)
        _ = url.port
    except ValueError:
        return False
    if (
        url.username is not None
        or url.password is not None
        or url.scheme not in {"", "http", "https"}
    ):
        return False
    if secure:
        return url.scheme == "https" and bool(url.hostname) and not url.fragment
    return bool(url.hostname) if url.scheme or href.startswith("//") else True


class _Declarations(HTMLParser):
    CDATA_CONTENT_ELEMENTS = (  # type: ignore[misc]
        *HTMLParser.CDATA_CONTENT_ELEMENTS,
        "textarea",
        "title",
        "noscript",
        "iframe",
        "xmp",
        "noembed",
        "noframes",
    )

    def __init__(self) -> None:
        super().__init__()
        self.inert: list[str] = []
        self.forms = self.autosubmit = 0
        self.in_form = False
        self.discovery: set[str] = set()
        self.incomplete = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in {"template", "svg", "math"}:
            self.inert.append(tag)
        if self.inert or tag not in {"form", "a", "link"}:
            return
        values = {key: (value or "").strip() for key, value in reversed(attrs)}
        if tag == "form":
            if self.in_form:
                return  # HTML ignores nested form starts.
            self.in_form = True
            if values.get("toolname") and values.get("tooldescription"):
                self.forms += 1
                self.autosubmit += int("toolautosubmit" in values)
        else:
            self.link(values.get("href", ""), values)

    def handle_endtag(self, tag: str) -> None:
        if not self.inert and tag == "form":
            self.in_form = False
        if self.inert and self.inert[-1] == tag:
            self.inert.pop()

    def link(self, href: str, params: dict[str, str]) -> None:
        rels = set(params.get("rel", "").lower().split())
        found = {_RELS[rel] for rel in rels & _RELS.keys()}
        media = params.get("type", "").partition(";")[0].strip().lower()
        if "alternate" in rels and media == "text/markdown":
            found.add("markdown_alternate")
        if "service-desc" in rels and media == "application/mcp-server-card+json":
            found.add("mcp_descriptor")
        if rels & _RESOURCE_RELS:
            return
        target = href.partition("#")[0].partition("?")[0]
        if (
            not found
            and ".well-known/" not in target
            and not target.endswith((*_GUIDES, "/auth.md"))
        ):
            return
        if not _usable(href):
            self.incomplete = True
            return
        self.discovery.update(found)
        # Recognize a linked descriptor, never an MCP word in a slug, a query or prose.
        path = urlsplit(href).path
        if path in _GUIDES:
            self.discovery.add(_GUIDES[path])
        if path == "/auth.md" and rels & {"help", "describedby"}:
            self.discovery.add("auth_guide")
        if match := re.fullmatch(r"(?:/|(?:\.\.?/)*)\.well-known/(.+)", path):
            name = match[1]
            if name in _PATHS:
                self.discovery.add(_PATHS[name])
            if name.partition("/")[0] == "oauth-protected-resource":
                self.discovery.add("oauth_resource")


def agent_access(html: str, headers: dict[str, str]) -> dict[str, object]:
    """Inspect bounded static input. Counts are declarations, not unique or usable tools."""
    parser = _Declarations()
    try:
        parser.feed(html[:500_000])
        parser.close()
    except AssertionError:  # HTMLParser raises on malformed marked sections.
        parser.incomplete = True
    parser.incomplete |= len(html) > 500_000 or bool(parser.inert) or "\ufffd" in html
    for key, value in headers.items():
        if key.lower() not in {"link", "www-authenticate"}:
            continue
        if len(value) >= MAX_STORED_HEADER_CHARS:
            parser.incomplete = True
        elif key.lower() == "link":
            try:
                for href, params in link_relations(value):
                    parser.link(href, params)
            except ValueError:
                parser.incomplete = True
        else:
            for part in parse_http_list(value):
                # RFC 9728 §5.1 permits other schemes as well as Bearer (e.g. DPoP).
                match = re.fullmatch(
                    r'(?:[\w.-]+\s+)?resource_metadata\s*=\s*"([^"]*)"', part, re.I
                )
                if match:
                    if _usable(match[1], secure=True):
                        parser.discovery.add("oauth_resource")
                    else:
                        parser.incomplete = True
    return {
        "webmcp_forms": parser.forms,
        "webmcp_autosubmit": parser.autosubmit,
        "discovery": sorted(parser.discovery),
        "incomplete": parser.incomplete,
    }
