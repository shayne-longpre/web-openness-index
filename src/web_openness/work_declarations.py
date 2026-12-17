"""Read declarations on the primary work, not every object in its JSON-LD graph."""

import json
from collections import Counter
from dataclasses import dataclass, field
from urllib.parse import urlsplit

MAX_LICENSE_VALUES = 50
MAX_VALUE_CHARS = 4_096
SUBSCRIPTION_BOOLEAN_IRIS = {
    f"{scheme}://schema.org/{name}": value
    for scheme in ("https", "http")
    for name, value in (("False", False), ("True", True))
}


@dataclass(slots=True)
class StructuredFindings:
    licenses: set[str] = field(default_factory=set)
    accessible_for_free: list[bool] = field(default_factory=list)
    requires_subscription: list[bool] = field(default_factory=list)
    subscription_unrecognized: bool = False
    ambiguous: bool = False


WORK_TYPES = {
    "Article",
    "NewsArticle",
    "ScholarlyArticle",
    "BlogPosting",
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
        and t.removeprefix("https://schema.org/").removeprefix("http://schema.org/") in allowed
        for t in (types if isinstance(types, list) else [types])
    )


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


def work_declarations(documents: list[str], page_url: str) -> StructuredFindings:
    findings = StructuredFindings()
    nodes = []
    for document in documents:
        try:
            payload = json.loads(document)
        except (ValueError, RecursionError):
            findings.ambiguous = True
            continue
        for node in payload if isinstance(payload, list) else [payload]:
            if isinstance(node, dict):
                nodes.append(node)
                if isinstance(graph := node.get("@graph"), list):
                    nodes.extend(n for n in graph if isinstance(n, dict))
    page_urls = _page_urls(nodes, page_url)
    works = []
    primary = []
    for node in nodes:
        if not _has_type(node.get("@type"), WORK_TYPES):
            continue
        if isinstance(node.get("url"), str) and node["url"] not in page_urls:
            continue
        page = node.get("mainEntityOfPage")
        if isinstance(page, dict):
            page = page.get("@id")
        if isinstance(page, str) and page.partition("#")[0] not in {"", *page_urls}:
            continue
        identifier = node.get("@id")
        if (
            not node.get("url")
            and not page
            and isinstance(identifier, str)
            and identifier.startswith(("http://", "https://"))
            and identifier.partition("#")[0] not in page_urls
        ):
            continue
        works.append(node)
        if isinstance(entity := node.get("mainEntity"), dict):
            if "@type" in entity:
                primary.append(entity)
            elif isinstance(ref := entity.get("@id"), str):
                matched = [n for n in nodes if n.get("@id") == ref]
                primary.extend(matched)
                findings.ambiguous |= len(matched) != 1
        if isinstance(page, str) and page.partition("#")[0] in page_urls:
            primary.append(node)
    candidates = primary or works
    if not candidates:
        return findings
    work = candidates[0]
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
    # A plan can be a separate node in the page graph. Resolve only unique local
    # references, never a similar plan name, unrelated Offer, or an external URL.
    ids = Counter(n["@id"] for n in nodes if isinstance(n.get("@id"), str))
    plans = {
        ref
        for n in nodes
        if isinstance(ref := n.get("@id"), str)
        and ref.startswith("#")
        and len(ref) > 1
        and ids[ref] == 1
        and _has_type(n.get("@type"), {"MediaSubscription"})
    }
    for candidate in candidates:
        _record_declarations(findings, candidate, plans)
    return findings


def _record_declarations(
    findings: StructuredFindings, work: dict[str, object], plans: set[str]
) -> None:
    _record_licenses(findings, work.get("license"))
    if (free := _schema_bool(work.get("isAccessibleForFree"))) is not None:
        findings.accessible_for_free.append(free)
    if "requiresSubscription" in work:
        sub = work["requiresSubscription"]
        for value in sub if isinstance(sub, list) else [sub]:
            if isinstance(value, dict) and (
                _has_type(value.get("@type"), {"MediaSubscription"})
                or (
                    set(value) == {"@id"}
                    and isinstance(value["@id"], str)
                    and value["@id"] in plans
                )
            ):
                findings.requires_subscription.append(True)
            elif (parsed := _subscription_bool(value)) is not None:
                findings.requires_subscription.append(parsed)
            else:
                findings.subscription_unrecognized = True


def _subscription_bool(value: object) -> bool | None:
    # Some publishers used the named schema.org Boolean rather than a JSON boolean.
    if isinstance(value, dict) and set(value) == {"@id"}:
        value = value["@id"]
        return SUBSCRIPTION_BOOLEAN_IRIS.get(value) if isinstance(value, str) else None
    if isinstance(value, str) and value in SUBSCRIPTION_BOOLEAN_IRIS:
        return SUBSCRIPTION_BOOLEAN_IRIS[value]
    return _schema_bool(value)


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
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        normalized = value.strip().lower()
        if normalized == "true":
            return True
        if normalized == "false":
            return False
    return None
