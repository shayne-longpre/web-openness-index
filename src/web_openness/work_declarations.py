"""Read declarations on the primary work, not every object in its JSON-LD graph."""

import json
import re
from collections import Counter
from dataclasses import dataclass, field
from urllib.parse import urlsplit

MAX_LICENSE_VALUES = 50
MAX_VALUE_CHARS = 4_096
SCHEMA_BOOLEAN_IRIS = {
    f"{scheme}://schema.org/{name}": value
    for scheme in ("https", "http")
    for name, value in (("False", False), ("True", True))
}


@dataclass(slots=True)
class StructuredFindings:
    licenses: set[str] = field(default_factory=set)
    accessible_for_free: list[bool] = field(default_factory=list)
    free_unrecognized: bool = False
    requires_subscription: list[bool] = field(default_factory=list)
    subscription_unrecognized: bool = False
    ambiguous: bool = False
    unreadable: bool = False
    properties: set[str] = field(default_factory=set)
    article_headline: str | None = None
    article_author: str | None = field(default=None, repr=False)
    article_body: str | None = field(default=None, repr=False)


ARTICLE_TYPES = {"Article", "NewsArticle", "ScholarlyArticle", "BlogPosting"}
WORK_TYPES = ARTICLE_TYPES | {
    "Book",
    "Chapter",
    "Dataset",
    "CreativeWork",
    "WebPage",
    "WebSite",
    "VideoObject",
    "AudioObject",
    "MediaObject",
    "Course",
}


def _has_type(types: object, allowed: set[str]) -> bool:
    return any(
        isinstance(t, str)
        and (
            t.removeprefix("https://schema.org/") in allowed
            or t.removeprefix("http://schema.org/") in allowed
        )
        for t in (types if isinstance(types, list) else [types])
    )


_PROSE = re.compile(r'(?<!\\)("(?:description|articleBody|text)"\s*:\s*")((?:[^"\\]|\\.)*)"')


def _document(raw: str, properties: set[str] | None = None) -> object:
    def unique_keys(pairs: list[tuple[str, object]]) -> dict[str, object]:
        node = dict(pairs)
        if len(node) != len(pairs):
            raise ValueError("duplicate JSON-LD key")
        # Collect decoded property names even on nested or unselected works.
        if properties is not None:
            properties.update({"license", "requiresSubscription"}.intersection(node))
        return node

    try:
        return json.loads(raw, object_pairs_hook=unique_keys)
    except json.JSONDecodeError as error:
        if not error.msg.startswith("Invalid control character"):
            raise

    # Some publishers paste multiline prose into a JSON string. Only escape
    # those breaks: strict=False would also repair broken IDs and declarations.
    def escape(match: re.Match[str]) -> str:
        prose = match[2].replace("\n", "\\n").replace("\r", "\\r").replace("\t", "\\t")
        return match[1] + prose + '"'

    return json.loads(_PROSE.sub(escape, raw), object_pairs_hook=unique_keys)


def _schema_context(node: dict[str, object]) -> bool:
    # Never resolve remote contexts. Keep accepting bare publisher fragments;
    # an explicit vocabulary must not redefine the terms we read.
    if "@context" not in node:
        return True
    context = node["@context"]
    if isinstance(context, dict) and set(context) == {"@vocab"}:
        context = context["@vocab"]
    return isinstance(context, str) and context.removesuffix("/") in {
        "http://schema.org",
        "https://schema.org",
    }


def _page_match(node: dict[str, object], page_urls: set[str]) -> bool | None:
    """True for an explicit primary link, False for a candidate, None for another page."""
    if not _schema_context(node):
        return None
    if "url" in node and (not isinstance(node["url"], str) or node["url"] not in page_urls):
        return None
    page = node.get("mainEntityOfPage")
    refs = (page.get("@id"), page.get("url")) if isinstance(page, dict) else (page,)
    names = {ref.partition("#")[0] for ref in refs if isinstance(ref, str)}
    if names - {"", *page_urls}:
        return None
    identifier = node.get("@id")
    if (
        not node.get("url")
        and not names
        and isinstance(identifier, str)
        and identifier.startswith(("http://", "https://"))
        and identifier.partition("#")[0] not in page_urls
    ):
        return None
    return bool(names & page_urls)


def _page_urls(nodes: list[dict[str, object]], page_url: str) -> set[str]:
    """A WebPage may explicitly connect its canonical ID to a shorter permalink."""
    page = urlsplit(page_url)
    urls = {page_url}
    for node in nodes:
        if node.get("@type") != "WebPage" or node.get("@id") != page_url:
            continue
        url = node.get("url")
        if not isinstance(url, str):
            continue
        try:
            parsed = urlsplit(url)
        except ValueError:
            continue
        if (parsed.scheme, parsed.netloc) == (page.scheme, page.netloc):
            urls.add(url)
    # Do not resolve competing aliases by picking whichever has a restriction.
    return urls if len(urls) <= 2 else {page_url}


def _matching_media(
    works: list[dict[str, object]], nodes: list[dict[str, object]], page_url: str
) -> list[dict[str, object]]:
    """Two separate scripts can describe a page and the single recording it names."""
    if len(works) != 2:
        return works
    page, media = sorted(works, key=lambda n: n.get("@type") != "WebPage")
    if (
        page.get("@type") != "WebPage"
        or page.get("url") != page_url
        or {"requiresSubscription", "isAccessibleForFree", "license", "mainEntity"} & page.keys()
        or not _has_type(media.get("@type"), {"VideoObject", "AudioObject"})
    ):
        return works
    name, title = media.get("name"), page.get("name")
    if not isinstance(name, str) or not name.strip() or not isinstance(title, str):
        return works
    origin = urlsplit(page_url)._replace(path="", query="", fragment="").geturl()
    sites = {
        site
        for node in nodes
        if node.get("@type") == "WebSite"
        and node.get("url") in (origin, origin + "/")
        and isinstance(site := node.get("name"), str)
        and site.strip()
    }
    titles = {name}
    if len(sites) == 1:
        site = sites.pop()
        titles.update(name + sep + site for sep in (" - ", " | ", " \u2013 ", " \u2014 "))
    return [media] if title in titles else works


def work_declarations(documents: list[str], page_url: str) -> StructuredFindings:
    findings = StructuredFindings()
    nodes = []
    for document in documents:
        try:
            payload = _document(document, findings.properties)
        except (ValueError, RecursionError):
            findings.ambiguous = True
            findings.unreadable = True
            continue
        for node in payload if isinstance(payload, list) else [payload]:
            if isinstance(node, dict) and _schema_context(node):
                nodes.append(node)
                if isinstance(graph := node.get("@graph"), list):
                    nodes.extend(n for n in graph if isinstance(n, dict) and _schema_context(n))
    page_urls = _page_urls(nodes, page_url)
    ids = Counter(n["@id"] for n in nodes if isinstance(n.get("@id"), str))
    unique = {n["@id"]: n for n in nodes if isinstance(n.get("@id"), str) and ids[n["@id"]] == 1}
    works = []
    primary = []
    for node in nodes:
        if not _has_type(node.get("@type"), WORK_TYPES):
            continue
        page_match = _page_match(node, page_urls)
        if page_match is None:
            continue
        works.append(node)
        if isinstance(entity := node.get("mainEntity"), dict):
            if "@type" not in entity and isinstance(ref := entity.get("@id"), str):
                entity = unique.get(ref)
            if not entity or _page_match(entity, page_urls) is None:
                findings.ambiguous = True
            else:
                primary.append(entity)
        if page_match:
            primary.append(node)
    candidates = primary or _matching_media(works, nodes, page_url)
    if not candidates:
        return findings
    work = candidates[0]
    if (
        not primary
        and len(works) == 1
        and not work.get("url")
        and _has_type(work.get("@type"), {"AudioObject", "VideoObject"})
        and any(node.get("@type") == "WebPage" for node in nodes)
    ):
        # A wrapper for a different URL cannot identify an unlinked recording.
        findings.ambiguous = True
        return findings
    if not _has_type(work.get("@type"), WORK_TYPES):
        findings.ambiguous = True
        return findings
    # Some publishers emit separate SEO and analytics descriptions of the
    # same article. A matching headline alone is not evidence of identity.
    headline = work.get("headline")
    if any(n != work for n in candidates) and not (
        primary
        and isinstance(headline, str)
        and headline.strip()
        and all(
            n.get("@type") == work.get("@type")
            and n.get("headline") == headline
            and isinstance(n.get("url"), str)
            and n["url"] in page_urls
            and n.get("mainEntityOfPage")
            for n in candidates
        )
    ):
        findings.ambiguous = True
        return findings
    # Keep the headline transient. Only the exact page may corroborate a heading,
    # never a graph containing an unlinked article or a different canonical URL.
    if (
        not findings.ambiguous
        and isinstance(headline, str)
        and _has_type(work.get("@type"), ARTICLE_TYPES)
        and (linked := _page_match(work, {page_url})) is not None
        and (linked or work.get("url") == page_url)
    ):
        findings.article_headline = " ".join(headline.split())
        # Only corroborate HTML. Never substitute JSON-LD prose for delivered paragraphs.
        if len(candidates) == 1:
            body = work.get("articleBody")
            if isinstance(body, str):
                findings.article_body = " ".join(body.split())
            author = work.get("author")
            if isinstance(author, list) and len(author) == 1:
                author = author[0]
            if (
                isinstance(author, dict)
                and _schema_context(author)
                and author.get("@type") == "Person"
            ):
                name = author.get("name")
                if isinstance(name, str):
                    findings.article_author = " ".join(name.split())
    # A plan can be a separate node in the page graph. Resolve only unique local
    # references, never a similar plan name, unrelated Offer, or an external URL.
    plans = {
        ref
        for ref, n in unique.items()
        if ref.startswith("#") and len(ref) > 1 and _has_type(n.get("@type"), {"MediaSubscription"})
    }
    for candidate in candidates:
        _record_declarations(findings, candidate, plans)
    return findings


def _record_declarations(
    findings: StructuredFindings, work: dict[str, object], plans: set[str]
) -> None:
    _record_licenses(findings, work.get("license"))
    if "isAccessibleForFree" in work:
        free = work["isAccessibleForFree"]
        if free == []:
            findings.free_unrecognized = True
        for item in free if isinstance(free, list) else [free]:
            if (parsed := _schema_bool(item)) is None:
                findings.free_unrecognized = True
            else:
                findings.accessible_for_free.append(parsed)
    if "requiresSubscription" in work:
        sub = work["requiresSubscription"]
        if sub == []:
            findings.subscription_unrecognized = True
        for value in sub if isinstance(sub, list) else [sub]:
            if isinstance(value, dict) and not _schema_context(value):
                findings.subscription_unrecognized = True
            elif isinstance(value, dict) and (
                _has_type(value.get("@type"), {"MediaSubscription"})
                or (
                    set(value) == {"@id"}
                    and isinstance(value["@id"], str)
                    and value["@id"] in plans
                )
            ):
                findings.requires_subscription.append(True)
            elif (parsed := _schema_bool(value)) is not None:
                findings.requires_subscription.append(parsed)
            else:
                findings.subscription_unrecognized = True


def _record_licenses(findings: StructuredFindings, value: object) -> None:
    if len(findings.licenses) >= MAX_LICENSE_VALUES:
        return
    if isinstance(value, str):
        bounded = " ".join(value.split())[:MAX_VALUE_CHARS]
        if bounded:
            findings.licenses.add(bounded)
    elif isinstance(value, list):
        for item in value:
            _record_licenses(findings, item)
    elif isinstance(value, dict):
        for key in ("@id", "url", "name"):
            candidate = value.get(key)
            if isinstance(candidate, str):
                _record_licenses(findings, candidate)
                break


def _schema_bool(value: object) -> bool | None:
    if isinstance(value, dict) and set(value) == {"@id"}:
        ref = value["@id"]
        return SCHEMA_BOOLEAN_IRIS.get(ref) if isinstance(ref, str) else None
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        if value in SCHEMA_BOOLEAN_IRIS:
            return SCHEMA_BOOLEAN_IRIS[value]
        normalized = value.strip().lower()
        if normalized == "true":
            return True
        if normalized == "false":
            return False
    return None
