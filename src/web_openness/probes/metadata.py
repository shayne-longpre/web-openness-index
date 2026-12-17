import json
import posixpath
import re
from collections.abc import Iterable
from html import unescape
from html.parser import HTMLParser
from urllib.parse import parse_qsl, urljoin, urlsplit

from web_openness.client import MAX_STORED_HEADER_CHARS, FetchResult
from web_openness.domains import registrable_domain
from web_openness.models import Confidence, Evidence, Observation, ObservationOutcome
from web_openness.probes.access_rules import page_directives
from web_openness.probes.base import ProbeContext, mark_absences_inconclusive, observation

FEED_TYPES = {
    "application/atom+xml",
    "application/feed+json",
    "application/rss+xml",
}
OPENAPI_JSON_TYPES = {
    "application/openapi+json",
    "application/vnd.oai.openapi+json",
}
INTERFACE_MEDIA_TYPES = OPENAPI_JSON_TYPES | {"application/schema+json"}
RESOURCE_RELS = {
    "canonical",
    "stylesheet",
    "icon",
    "preload",
    "modulepreload",
    "prefetch",
    "preconnect",
    "dns-prefetch",
}
INTERFACE_RELS = {
    "service-desc",
    "service-doc",
    "service-meta",
    "api-catalog",
    "agent-skills",
    "auth-md",
    "oauth-protected-resource",
    "https://api.w.org/",  # WordPress publishes its REST root via this relation.
}
INTERFACE_PATHS = {
    "agent.openapi": ("openapi", "swagger"),
    "agent.graphql": ("graphql",),
    "agent.mcp": ("mcp", "model-context-protocol"),
    "agent.a2a": ("a2a", "agent2agent"),
    "agent.agent_card": ("agent-card",),
    "agent.api_documentation": ("api-docs", "openapi", "swagger"),
}
MAX_DISCOVERED_LINKS = 50
MAX_TEXT_CHARS = 4_096
MAX_LINK_TEXT_CHARS = 256
MAX_JSON_LD_CHARS = 100_000

DISCOVERY_MARKERS: dict[str, tuple[str, ...]] = {
    "legal.policy_links": (
        "acceptable-use",
        "legal",
        "privacy",
        "terms",
        "tos",
    ),
    "legal.license_links": ("copyright", "license", "licensing"),
    "economic.pricing_links": ("membership", "plans", "pricing", "subscribe", "subscription"),
    "economic.registration_links": ("create-account", "log-in", "login", "register", "sign-up"),
}


class MetadataHTMLParser(HTMLParser):
    CDATA_CONTENT_ELEMENTS = (  # type: ignore[misc]
        *HTMLParser.CDATA_CONTENT_ELEMENTS,
        "textarea",
        "title",
        "noscript",
        "iframe",
        "xmp",
    )

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.has_json_ld = False
        self.has_open_graph = False
        self.robots_meta: list[tuple[str, str]] = []
        self.feeds: set[str] = set()
        self.feed_overflow = False
        self.base_href: str | None = None
        self.canonical_urls: list[str] = []
        self.canonical_overflow = False
        self.manifest_urls: list[str] = []
        self.opensearch_urls: list[str] = []
        self.interface_links: list[tuple[dict[str, object], set[str]]] = []
        self.interface_overflow = False
        self.page_link_overflow = False
        self.page_links: list[dict[str, str]] = []
        self.json_ld_documents: list[str] = []
        self.html_language: str | None = None
        self._html_seen = False
        self._inert: list[str] = []
        self.generator: str | None = None
        self._title_parts: list[str] = []
        self._title_chars = 0
        self._json_ld_parts: list[str] = []
        self._json_ld_chars = 0
        self._in_title = False
        self._title_complete = False
        self._in_json_ld = False
        self._current_anchor: dict[str, str] | None = None

    @property
    def title(self) -> str | None:
        value = " ".join("".join(self._title_parts).split())
        return value[:MAX_TEXT_CHARS] or None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag = tag.lower()
        if tag in {"template", "svg", "math"}:
            self._inert.append(tag)
        if self._inert or self._in_title:
            return
        # HTML retains the first occurrence of a duplicate attribute.
        values = {key.lower(): value or "" for key, value in reversed(attrs)}
        if tag == "base" and "href" in values and self.base_href is None:
            self.base_href = values["href"].strip()
        if tag == "html" and not self._html_seen:
            self._html_seen = True
            self.html_language = _bounded(values.get("lang"))
        if tag == "title" and not self._title_complete:
            self._in_title = True
        if (
            tag == "script"
            and values.get("type", "").partition(";")[0].strip().lower() == "application/ld+json"
        ):
            self.has_json_ld = True
            self._in_json_ld = True
            self._json_ld_parts = []
            self._json_ld_chars = 0
        if tag == "meta":
            name = values.get("name", "").strip().lower()
            if name in {
                "robots",
                "googlebot",
                "bingbot",
                "googlebot-news",
                "googlebot-image",
                "applebot",
            }:
                self.robots_meta.append((name, values.get("content", "")))
            if any(values.get(key, "").lower().startswith("og:") for key in ("property", "name")):
                self.has_open_graph = True
            if values.get("name", "").lower() == "generator" and not self.generator:
                self.generator = _bounded(values.get("content"))
        if tag == "link":
            self._record_link(values, tag)
        elif tag == "a":
            self._current_anchor = {"href": values.get("href", "").strip(), "text": ""}
            self._record_interface_link(values, tag)

    def handle_endtag(self, tag: str) -> None:
        tag = tag.lower()
        if self._inert:
            if tag == self._inert[-1]:
                self._inert.pop()
            return
        if tag == "title" and self._in_title:
            self._in_title = False
            self._title_complete = True
        if tag == "script" and self._in_json_ld:
            document = "".join(self._json_ld_parts).strip()
            if document:
                self.json_ld_documents.append(document[:MAX_JSON_LD_CHARS])
            self._in_json_ld = False
            self._json_ld_parts = []
        if tag == "a" and self._current_anchor is not None:
            href = self._current_anchor["href"]
            text = _bounded(self._current_anchor["text"], limit=MAX_LINK_TEXT_CHARS) or ""
            if href and _is_discovery_candidate(href, text):
                if len(self.page_links) >= MAX_DISCOVERED_LINKS or len(href) > MAX_TEXT_CHARS:
                    self.page_link_overflow = True
                else:
                    self.page_links.append({"href": href, "text": text})
            self._current_anchor = None

    def handle_data(self, data: str) -> None:
        if self._inert:
            return
        if self._in_title:
            chunk = unescape(data)[: MAX_TEXT_CHARS - self._title_chars]
            if chunk:
                self._title_parts.append(chunk)
                self._title_chars += len(chunk)
        if self._in_json_ld:
            chunk = data[: MAX_JSON_LD_CHARS - self._json_ld_chars]
            if chunk:
                self._json_ld_parts.append(chunk)
                self._json_ld_chars += len(chunk)
        if self._current_anchor is not None:
            text = self._current_anchor["text"]
            self._current_anchor["text"] = text + data[: MAX_LINK_TEXT_CHARS - len(text)]

    def _record_link(self, values: dict[str, str], tag: str) -> None:
        rels = {part.lower() for part in values.get("rel", "").split()}
        media_type = values.get("type", "").lower().split(";", maxsplit=1)[0].strip()
        href = values.get("href", "").strip()
        if "href" not in values:
            return
        if "alternate" in rels and media_type in FEED_TYPES:
            if len(href) <= MAX_TEXT_CHARS and len(self.feeds) < MAX_DISCOVERED_LINKS:
                self.feeds.add(href)
            elif href not in self.feeds:
                self.feed_overflow = True
        if "canonical" in rels:
            if len(self.canonical_urls) < MAX_DISCOVERED_LINKS:
                self.canonical_urls.append(href)
            else:
                self.canonical_overflow = True
        if "manifest" in rels and len(self.manifest_urls) < MAX_DISCOVERED_LINKS:
            self.manifest_urls.append(href)
        if (
            "search" in rels
            and media_type == "application/opensearchdescription+xml"
            and len(self.opensearch_urls) < MAX_DISCOVERED_LINKS
        ):
            self.opensearch_urls.append(href)
        self._record_interface_link(values, tag)

    def _record_interface_link(self, values: dict[str, str], tag: str) -> None:
        href = values.get("href", "").strip()
        if not href:
            return
        rels = {part.lower() for part in values.get("rel", "").split()}
        media_type = values.get("type", "").lower().split(";", maxsplit=1)[0].strip()
        # Resource hints and a page's canonical URL are not tool advertisements.
        service = bool(rels & INTERFACE_RELS)
        if not service and (rels & RESOURCE_RELS or media_type in FEED_TYPES):
            return
        kinds = _interface_kinds(href, rels, media_type)
        if not (kinds or service or media_type in INTERFACE_MEDIA_TYPES):
            return
        entry: tuple[dict[str, object], set[str]] = (
            {"href": href, "rel": sorted(rels), "type": media_type or None, "tag": tag},
            kinds,
        )
        if entry in self.interface_links:
            return
        if len(self.interface_links) >= MAX_DISCOVERED_LINKS or len(href) > MAX_TEXT_CHARS:
            self.interface_overflow = True
            return
        self.interface_links.append(entry)

    def add_header_links(self, header: str, response_url: str) -> None:
        # HTTP links use the response URL, never an HTML <base>. Limit discovery
        # to explicit service relations, not preloads or unrelated asset paths.
        if len(header) >= MAX_STORED_HEADER_CHARS:
            self.interface_overflow = True
            return
        try:
            for href, params in _service_links(header):
                if url := _http_url(response_url, href):
                    self._record_interface_link({**params, "href": url}, "header")
                else:
                    self.interface_overflow = True
        except ValueError:
            self.interface_overflow = True


class MetadataProbe:
    name = "homepage_metadata"

    async def collect(self, context: ProbeContext) -> dict[str, Observation]:
        html = context.shared.get("homepage_html")
        evidence_value = context.shared.get("homepage_evidence")
        evidence = [evidence_value] if isinstance(evidence_value, Evidence) else []
        if not isinstance(html, str):
            return _unknown_metadata(
                "homepage HTML was unavailable",
                evidence,
                outcome=_metadata_unavailable_outcome(context),
            )

        parser = MetadataHTMLParser()
        parser.feed(html)
        response = context.shared.get("homepage_response")
        base_url = (
            response.final_url
            if isinstance(response, FetchResult) and response.final_url
            else context.page_url
        )
        if isinstance(response, FetchResult):
            parser.add_header_links(response.headers.get("link", ""), base_url)
        page_site = _site(base_url)
        if parser.base_href is not None:
            base_url = _http_url(base_url, parser.base_href) or base_url
        feeds = _absolute_urls(base_url, parser.feeds)
        canonicals = _absolute_urls(base_url, parser.canonical_urls)
        canonical = canonicals[0] if len(canonicals) == 1 else None
        manifest = _first_absolute_url(base_url, parser.manifest_urls)
        opensearch = _first_absolute_url(base_url, parser.opensearch_urls)
        interface_links, interface_kinds, invalid_link = _absolute_interface_links(
            base_url, parser.interface_links, page_site
        )
        incomplete = parser.interface_overflow or invalid_link
        discovery_links = _classify_discovery_links(base_url, parser.page_links)
        candidates = interface_kinds.pop("agent.openapi")
        # Prefer an explicitly advertised machine representation over a human Swagger UI.
        preferred = [
            target
            for link in interface_links
            if isinstance(target := link.get("url"), str) and link.get("type") in OPENAPI_JSON_TYPES
        ]
        named_specs = [
            url
            for url in candidates
            if (parts := urlsplit(url)).path.lower().rsplit("/", 1)[-1]
            in {
                "openapi.json",
                "swagger.json",
                "openapi.yaml",
                "swagger.yaml",
                "openapi.yml",
                "swagger.yml",
            }
            or (
                parts.path.lower().endswith(("/openapi", "/swagger"))
                and ("f", "json") in parse_qsl(parts.query)
            )
        ]
        if not (isinstance(response, FetchResult) and response.truncated) and not incomplete:
            # Only one permitted description is checked. Do not spend that
            # request on YAML when a JSON representation was advertised.
            choices = dict.fromkeys([*preferred, *named_specs])
            context.shared["openapi_candidates"] = sorted(
                choices, key=lambda url: urlsplit(url).path.lower().endswith((".yaml", ".yml"))
            )
        json_ld_types, parsed_json_ld = _json_ld_types(parser.json_ld_documents)

        observations = {
            "crawler.page_directives": page_directives(
                parser.robots_meta,
                response if isinstance(response, FetchResult) else None,
                evidence,
            ),
            "metadata.json_ld": _presence(
                parser.has_json_ld, "homepage JSON-LD script tag detection", evidence
            ),
            "metadata.json_ld_types": observation(
                json_ld_types,
                confidence=(
                    Confidence.CONFIRMED
                    if parsed_json_ld
                    else Confidence.UNKNOWN
                    if parser.has_json_ld
                    else Confidence.NO_EVIDENCE
                ),
                score=1.0 if parsed_json_ld or not parser.has_json_ld else 0.0,
                method=(
                    "bounded JSON-LD parsing"
                    if parsed_json_ld
                    else "JSON-LD was present but could not be parsed"
                    if parser.has_json_ld
                    else "no JSON-LD script tag was observed"
                ),
                evidence=evidence,
                outcome=(
                    ObservationOutcome.ERROR if parser.has_json_ld and not parsed_json_ld else None
                ),
            ),
            "metadata.open_graph": _presence(
                parser.has_open_graph, "homepage Open Graph tag detection", evidence
            ),
            "metadata.feeds": observation(
                feeds,
                confidence=Confidence.CONFIRMED if feeds else Confidence.NO_EVIDENCE,
                score=1.0,
                method="homepage alternate-link feed discovery",
                evidence=evidence,
            ),
            "metadata.html_title": _value_or_no_evidence(
                parser.title, "homepage title element", evidence
            ),
            "metadata.html_language": _value_or_no_evidence(
                parser.html_language, "homepage html lang attribute", evidence
            ),
            "metadata.canonical_url": _value_or_no_evidence(
                canonical, "homepage canonical link", evidence
            ),
            "metadata.generator": _value_or_no_evidence(
                parser.generator, "homepage generator meta tag", evidence
            ),
            "metadata.web_manifest_url": _value_or_no_evidence(
                manifest, "homepage web manifest link", evidence
            ),
            "metadata.opensearch_url": _value_or_no_evidence(
                opensearch, "homepage OpenSearch description link", evidence
            ),
            "agent.interface_links": observation(
                interface_links,
                confidence=Confidence.POSSIBLE if interface_links else Confidence.NO_EVIDENCE,
                score=0.6 if interface_links else 1.0,
                method="candidate links in HTML and HTTP Link; not proof of a working interface",
                evidence=evidence,
            ),
            **{
                key: observation(
                    urls,
                    confidence=Confidence.POSSIBLE if urls else Confidence.NO_EVIDENCE,
                    score=0.6 if urls else 1.0,
                    method="advertised link or naming clue; not proof of a working interface",
                    evidence=evidence,
                )
                for key, urls in interface_kinds.items()
            },
            **{
                key: observation(
                    links,
                    confidence=Confidence.POSSIBLE if links else Confidence.NO_EVIDENCE,
                    score=0.6 if links else 1.0,
                    method="candidate discovery from a strongly named homepage link",
                    evidence=evidence,
                )
                for key, links in discovery_links.items()
            },
        }
        truncated = isinstance(response, FetchResult) and response.truncated
        issues = {}
        for key, item in observations.items():
            if item.outcome == ObservationOutcome.NO_EVIDENCE and (
                (incomplete and key.startswith("agent."))
                or (parser.page_link_overflow and key in DISCOVERY_MARKERS)
            ):
                issues[key] = "incomplete discovery input; absence could not be established"
        for key, urls, resolved in (
            ("metadata.web_manifest_url", parser.manifest_urls, manifest),
            ("metadata.opensearch_url", parser.opensearch_urls, opensearch),
        ):
            if urls and resolved is None:
                issues[key] = "no usable HTTP(S) target among the first 50 declarations"
        if parser.canonical_urls and (
            len(canonicals) != 1
            or parser.canonical_overflow
            or any(_http_url(base_url, href) is None for href in parser.canonical_urls)
        ):
            issues["metadata.canonical_url"] = (
                "canonical declaration was invalid, conflicting, or over the link limit"
            )
        if parser.feed_overflow or any(
            not href or _http_url(base_url, href) is None for href in parser.feeds
        ):
            issues["metadata.feeds"] = (
                "feed declarations exceeded the link limit or included an invalid URL"
            )
        if truncated:
            issues.update(
                {
                    key: "truncated HTML cannot establish a complete or unambiguous link result"
                    for key in (
                        "metadata.feeds",
                        "metadata.canonical_url",
                        "metadata.web_manifest_url",
                        "metadata.opensearch_url",
                    )
                }
            )
            observations = mark_absences_inconclusive(
                observations,
                method="homepage HTML was truncated; absence could not be established",
                evidence=evidence,
            )
        for key, reason in issues.items():
            observations[key] = observation(
                None, confidence=Confidence.UNKNOWN, score=0, method=reason, evidence=evidence
            )
        return observations


def _unknown_metadata(
    method: str,
    evidence: list[Evidence],
    *,
    outcome: ObservationOutcome,
) -> dict[str, Observation]:
    return {
        key: observation(
            None,
            confidence=Confidence.UNKNOWN,
            score=0.0,
            method=method,
            evidence=evidence,
            outcome=outcome,
        )
        for key in (
            "crawler.page_directives",
            "metadata.json_ld",
            "metadata.json_ld_types",
            "metadata.open_graph",
            "metadata.feeds",
            "metadata.html_title",
            "metadata.html_language",
            "metadata.canonical_url",
            "metadata.generator",
            "metadata.web_manifest_url",
            "metadata.opensearch_url",
            "agent.interface_links",
            "agent.graphql",
            "agent.oauth_metadata",
            "agent.mcp",
            "agent.a2a",
            "agent.agent_card",
            "agent.api_documentation",
            *DISCOVERY_MARKERS,
        )
    }


def _metadata_unavailable_outcome(context: ProbeContext) -> ObservationOutcome:
    if context.shared.get("robots_allows_followup") is not True:
        return ObservationOutcome.SKIPPED
    response = context.shared.get("homepage_response")
    if (
        isinstance(response, FetchResult)
        and response.error is None
        and response.status_code is not None
    ):
        return ObservationOutcome.SKIPPED
    return ObservationOutcome.ERROR


def _presence(value: bool, method: str, evidence: list[Evidence]) -> Observation:
    return observation(
        value,
        confidence=Confidence.CONFIRMED if value else Confidence.NO_EVIDENCE,
        score=1.0,
        method=method,
        evidence=evidence,
    )


def _value_or_no_evidence(
    value: object,
    method: str,
    evidence: list[Evidence],
) -> Observation:
    return observation(
        value,
        confidence=Confidence.CONFIRMED if value is not None else Confidence.NO_EVIDENCE,
        score=1.0,
        method=method,
        evidence=evidence,
    )


def _absolute_urls(base_url: str, values: Iterable[str]) -> list[str]:
    return sorted({resolved for value in values if (resolved := _http_url(base_url, value))})


def _first_absolute_url(base_url: str, values: list[str]) -> str | None:
    for value in values:
        if value and (resolved := _http_url(base_url, value)):
            return resolved
    return None


def _site(url: str) -> str | None:
    try:
        return registrable_domain(urlsplit(url).hostname or "")
    except ValueError:
        return None


def _absolute_interface_links(
    base_url: str,
    values: list[tuple[dict[str, object], set[str]]],
    page_site: str | None,
) -> tuple[list[dict[str, object]], dict[str, list[str]], bool]:
    resolved: list[dict[str, object]] = []
    invalid = False
    classified: dict[str, set[str]] = {
        key: set() for key in (*INTERFACE_PATHS, "agent.oauth_metadata")
    }
    for value, kinds in values:
        url = _http_url(base_url, str(value["href"]))
        if url is None:
            invalid = True
            continue
        # The same target may have several relations or media types.
        target = _site(url)
        same_site = target == page_site if target and page_site else None
        entry = {**value, "url": url, "same_site": same_site}
        del entry["href"]
        if entry not in resolved:
            resolved.append(entry)
        for key in kinds:
            classified[key].add(url)
    return resolved, {key: sorted(urls) for key, urls in classified.items()}, invalid


def _classify_discovery_links(
    base_url: str,
    values: list[dict[str, str]],
) -> dict[str, list[dict[str, str]]]:
    classified: dict[str, list[dict[str, str]]] = {key: [] for key in DISCOVERY_MARKERS}
    seen: dict[str, set[str]] = {key: set() for key in DISCOVERY_MARKERS}
    for value in values:
        url = _http_url(base_url, value["href"])
        if url is None:
            continue
        text = _bounded(value.get("text"), limit=MAX_LINK_TEXT_CHARS) or ""
        haystack = f"{urlsplit(url).path} {text}".lower().replace("_", "-")
        for key, markers in DISCOVERY_MARKERS.items():
            if url in seen[key] or not any(
                _contains_marker(haystack, marker) for marker in markers
            ):
                continue
            seen[key].add(url)
            classified[key].append({"url": url, "text": text})
    return classified


def _is_discovery_candidate(href: str, text: str) -> bool:
    try:
        path = urlsplit(href).path
    except ValueError:
        return False
    haystack = f"{path} {text}".lower().replace("_", "-")
    return any(
        _contains_marker(haystack, marker)
        for markers in DISCOVERY_MARKERS.values()
        for marker in markers
    )


def _contains_marker(haystack: str, marker: str) -> bool:
    tokens = set(re.findall(r"[a-z0-9]+", haystack))
    marker_tokens = re.findall(r"[a-z0-9]+", marker)
    if len(marker_tokens) == 1:
        return marker_tokens[0] in tokens
    normalized = "-".join(re.findall(r"[a-z0-9]+", haystack))
    return "-".join(marker_tokens) in normalized


def _json_ld_types(documents: list[str]) -> tuple[list[str], bool]:
    types: set[str] = set()
    parsed_any = False

    for document in documents:
        try:
            payload = json.loads(document)
        except (ValueError, RecursionError):
            continue
        parsed_any = True
        stack = [payload]
        while stack:
            value = stack.pop()
            if isinstance(value, dict):
                item_type = value.get("@type")
                if isinstance(item_type, str):
                    types.add(item_type[:MAX_TEXT_CHARS])
                elif isinstance(item_type, list):
                    types.update(
                        item[:MAX_TEXT_CHARS] for item in item_type if isinstance(item, str)
                    )
                stack.extend(value.values())
            elif isinstance(value, list):
                stack.extend(value)
    return sorted(types), parsed_any


def _interface_kinds(href: str, rels: set[str], media_type: str) -> set[str]:
    # Use the same token boundaries for discovery and classification. A
    # redirect query, fragment or unrelated word is not a protocol marker.
    try:
        parsed = urlsplit(href)
    except ValueError:
        return set()
    path = posixpath.normpath(parsed.path.lower())
    if path.endswith((".css", ".js", ".ico", ".jpg", ".jpeg", ".png", ".svg", ".webp")):
        return set()
    parts = path.strip("/").split("/")
    # A topic archive isn't an advertised interface, even when its slug
    # exactly names a protocol (as on Simon Willison's site).
    if len(parts) >= 2 and parts[-2] in {"tag", "tags", "category", "categories", "topics"}:
        parts.pop()
    kinds = {
        key
        for key, names in INTERFACE_PATHS.items()
        if any(_named_path_component(part, name) for part in parts for name in names)
    }
    if "service-doc" in rels or parts[-1] in {"developer", "developers"}:
        kinds.add("agent.api_documentation")
    if media_type in OPENAPI_JSON_TYPES:
        kinds.add("agent.openapi")
    if (parsed.hostname or "").startswith("mcp."):
        kinds.add("agent.mcp")
    if (
        len(parts) >= 2
        and parts[-2] == ".well-known"
        and parts[-1] in {"agent.json", "agent-card.json"}
    ):
        kinds.update(("agent.a2a", "agent.agent_card"))
    if "oauth-protected-resource" in rels or re.search(
        r"/\.well-known/(?:oauth-protected-resource|oauth-authorization-server|openid-configuration)(?:/|$)",
        path,
    ):
        kinds.add("agent.oauth_metadata")
    return kinds


def _service_links(header: str) -> Iterable[tuple[str, dict[str, str]]]:
    """RFC 8288 subset. Commas can occur inside targets and quoted parameters."""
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
        if "anchor" not in params and INTERFACE_RELS.intersection(
            params.get("rel", "").lower().split()
        ):
            yield target[1], params
        pos += 1


_LINK_TARGET = re.compile(r'\s*<([^<>"\s]+)>\s*')
_LINK_PARAM = re.compile(r';\s*([\w.-]+)\s*(?:=\s*(?:"((?:[^"\\]|\\.)*)"|([^\s;,"]+))\s*)?')


def _named_path_component(part: str, name: str) -> bool:
    if name in {"mcp", "model-context-protocol", "agent-card"}:
        # The name alone or its descriptor is a clue; an article slug or
        # an asset such as agent-card.svg is not.
        return part in {name, name + ".json"} or (
            name == "mcp" and part in {"mcp-server", "mcp-server-card.json"}
        )
    return part == name or part.startswith((name + "-", name + "."))


def _http_url(base_url: str, value: str) -> str | None:
    try:
        resolved = urljoin(base_url, value)
        parsed = urlsplit(resolved)
        _ = parsed.port  # Reject malformed port declarations without attempting a fetch.
    except ValueError:
        return None
    if (
        parsed.scheme in {"http", "https"}
        and parsed.hostname is not None
        and parsed.username is None
        and parsed.password is None
        and not any(character.isspace() for character in parsed.netloc)
    ):
        return resolved
    return None


def _bounded(value: str | None, *, limit: int = MAX_TEXT_CHARS) -> str | None:
    if value is None:
        return None
    normalized = " ".join(value.split())
    return normalized[:limit] or None
