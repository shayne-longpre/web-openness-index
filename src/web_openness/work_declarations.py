"""Read declarations on the primary work, not every object in its JSON-LD graph."""

import json
from dataclasses import dataclass, field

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


def _is_work(types: object) -> bool:
    return any(
        isinstance(t, str)
        and t.removeprefix("https://schema.org/").removeprefix("http://schema.org/") in WORK_TYPES
        for t in (types if isinstance(types, list) else [types])
    )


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
    works = []
    primary = []
    for node in nodes:
        if not _is_work(node.get("@type")):
            continue
        if isinstance(node.get("url"), str) and node["url"] != page_url:
            continue
        page = node.get("mainEntityOfPage")
        if isinstance(page, dict):
            page = page.get("@id")
        if isinstance(page, str) and page.partition("#")[0] not in {"", page_url}:
            continue
        identifier = node.get("@id")
        if (
            not node.get("url")
            and not page
            and isinstance(identifier, str)
            and identifier.startswith(("http://", "https://"))
            and identifier.partition("#")[0] != page_url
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
        if isinstance(page, str) and page.partition("#")[0] == page_url:
            primary.append(node)
    candidates = primary or works
    if not candidates:
        return findings
    if any(n != candidates[0] for n in candidates):
        findings.ambiguous = True
        return findings
    work = candidates[0]
    if not _is_work(work.get("@type")):
        findings.ambiguous = True
        return findings
    _record_licenses(findings, work.get("license"))
    if (free := _schema_bool(work.get("isAccessibleForFree"))) is not None:
        findings.accessible_for_free.append(free)
    if "requiresSubscription" in work:
        sub = work["requiresSubscription"]
        for value in sub if isinstance(sub, list) else [sub]:
            if isinstance(value, dict) and value.get("@type") in (
                "MediaSubscription",
                "https://schema.org/MediaSubscription",
                "http://schema.org/MediaSubscription",
            ):
                findings.requires_subscription.append(True)
            elif (parsed := _subscription_bool(value)) is not None:
                findings.requires_subscription.append(parsed)
            else:
                findings.subscription_unrecognized = True
    return findings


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
