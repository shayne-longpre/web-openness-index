"""Inspect declarations in a response without executing scripts, tools or link requests."""

import hashlib
import re
from collections.abc import Iterator
from html.parser import HTMLParser
from urllib.parse import urlsplit
from urllib.request import parse_http_list

from web_openness.client import MAX_STORED_HEADER_CHARS, FetchResult
from web_openness.static_html import parse_static_html

_LINK_TARGET = re.compile(r'\s*<([^<>"\s]+)>\s*')
_LINK_PARAM = re.compile(r';\s*([\w.-]+)\s*(?:=\s*(?:"((?:[^"\\]|\\.)*)"|([^\s;,"]*))\s*)?')
# Ignore an empty trailing parameter or empty list members, never a partial target.
_LINK_END = re.compile(r"(?:;[ \t]*)?(?:(?:,[ \t]*)+|\Z)")


def link_relations(header: str) -> Iterator[tuple[str, dict[str, str]]]:
    """RFC 8288 subset. Commas in targets and quoted parameters are not separators."""
    pos = 0
    while pos < len(header):
        target = _LINK_TARGET.match(header, pos)
        if not target:
            raise ValueError("malformed Link target")
        pos = target.end()
        params: dict[str, str] = {}
        empty_nonce = False
        while param := _LINK_PARAM.match(header, pos):
            pos = param.end()
            name = param[1].lower()
            if param[3] == "":  # Some preload hints emit nonce= without a value.
                if name != "nonce":
                    raise ValueError("empty Link parameter")
                empty_nonce = True
            params.setdefault(name, param[2] or param[3] or "")
        end = _LINK_END.match(header, pos)
        if not end or (empty_nonce and params.get("rel", "").lower() != "preload"):
            raise ValueError("malformed Link parameter")
        pos = end.end()
        if "anchor" not in params:
            yield target[1], params


_RELS = {
    "ard": "agent_manifest",
    "ai-catalog": "ai_catalog",
    "agent-skills": "skills_index",
    "agent-card": "agent_card",
    "mcp-server-card": "mcp_descriptor",
    "webmcp-manifest": "webmcp_manifest",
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
    "webmcp.json": "webmcp_manifest",  # A discovery hint, not a remote MCP server.
    "ucp": "ucp_profile",
}
_GUIDES = {"/llms.txt": "llms_guide", "/llms-full.txt": "llms_bundle"}
_RESOURCE_RELS = {"preload", "canonical", "icon", "stylesheet", "prefetch", "modulepreload"}
_SCRIPT_TYPES = {"", "module", "text/javascript", "application/javascript"}
_MODEL_CONTEXT = re.compile(r"\.\s*modelContext\b")
_TOOL_API = re.compile(r"\.\s*(?:registerTool|provideContext)\b")
_PLACEHOLDER = re.compile(r"""(["'])(\ufffd+)\1""")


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
        # Count literal replacement characters, not decoded &#xfffd; references.
        super().__init__(convert_charrefs=False)
        self.text_replacements = 0
        self.script_placeholders = 0
        self.inert: list[str] = []
        self.form_names: list[str] = []
        self.autosubmit = 0
        self.in_form = False
        self.inline_script = self.webmcp_reference = False
        self.discovery: set[str] = set()
        self.incomplete = False
        self.html_incomplete = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in {"template", "svg", "math"}:
            self.inert.append(tag)
        if self.inert or tag not in {"form", "a", "link", "script"}:
            return
        values = {key: (value or "").strip() for key, value in reversed(attrs)}
        if tag == "script":
            media = values.get("type", "").partition(";")[0].strip().lower()
            self.inline_script = "src" not in values and media in _SCRIPT_TYPES
        elif tag == "form":
            if self.in_form:
                return  # HTML ignores nested form starts.
            self.in_form = True
            if values.get("toolname") and values.get("tooldescription"):
                self.form_names.append(values["toolname"])
                self.autosubmit += int("toolautosubmit" in values)
        else:
            self.link(values.get("href", ""), values)

    def handle_endtag(self, tag: str) -> None:
        if tag == "script":
            self.inline_script = False
        if not self.inert and tag == "form":
            self.in_form = False
        if self.inert and self.inert[-1] == tag:
            self.inert.pop()

    def handle_data(self, data: str) -> None:
        # Damage to ordinary copy or CSS cannot obscure an agent declaration.
        # Keep ambiguous markup and executable scripts out of this exemption.
        if (
            "\ufffd" in data
            and self.cdata_elem in (None, "style")
            and "<" not in data
            and (">" not in data or self.cdata_elem == "style")
        ):
            self.text_replacements += data.count("\ufffd")
        # Includes feature checks, comments and strings; never evidence of registration.
        if self.inline_script and _MODEL_CONTEXT.search(data) and _TOOL_API.search(data):
            self.webmcp_reference = True
        if self.inline_script and "\ufffd" in data:
            # Decoder libraries can explicitly *emit* U+FFFD as their fallback string.
            self.script_placeholders += sum(len(m[2]) for m in _PLACEHOLDER.finditer(data))

    def summary(self) -> dict[str, object]:
        return {
            "webmcp_forms": len(self.form_names),
            "webmcp_autosubmit": self.autosubmit,
            "discovery": sorted(self.discovery),
            "incomplete": self.incomplete,
        }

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


def read_declarations(
    html: str, headers: dict[str, str], *, max_chars: int, source: FetchResult | None = None
) -> _Declarations:
    """Inspect bounded input. Keep raw form names in memory only for classification."""
    parser = _Declarations()
    # A bad discovery link can obscure other links, but not forms or inline code.
    parsed = parse_static_html(parser, html[:max_chars])
    replacements = html.count("\ufffd") - parser.text_replacements
    if (
        parser.script_placeholders
        and source is not None
        and source.status_code == 200
        and not source.error
        and not source.truncated
        and source.decoded_text() == html
        and source.body == html.encode()
        and hashlib.sha256(source.body).hexdigest() == source.evidence.content_sha256
    ):
        replacements -= parser.script_placeholders
    parser.html_incomplete = (
        not parsed or len(html) > max_chars or bool(parser.inert) or bool(replacements)
    )
    parser.incomplete |= parser.html_incomplete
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
    return parser


def agent_access(html: str, headers: dict[str, str]) -> dict[str, object]:
    """Counts are declarations, not unique or usable tools."""
    return read_declarations(html, headers, max_chars=500_000).summary()
