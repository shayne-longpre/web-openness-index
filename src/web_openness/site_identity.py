"""Evidence about site names. No navigation permissions or access labels live here."""

import re
from collections.abc import Mapping, Set

from web_openness.domains import site_root

_ENDPOINT = re.compile(r"(?i:https)://([A-Za-z0-9.-]+)(?::443)?(/(?:robots\.txt)?)?", re.ASCII)


def distinct_sites(source: str, target: str) -> bool:
    before, after = site_root(source), site_root(target)
    return bool(before and after and before != after)


def external_host(source: str, location: str) -> str | None:
    """Reduce one root-to-root or policy-to-policy hop to a hostname, or keep nothing."""
    start = _ENDPOINT.fullmatch(source)
    end = _ENDPOINT.fullmatch("https:" + location if location.startswith("//") else location)
    if not start or not end or (start[2] or "/") != (end[2] or "/"):
        return None
    host = end[1].lower()
    return host if distinct_sites(start[1].lower(), host) else None


def relationship(
    source: str,
    target: str | None,
    *,
    stage: str,
    status: int,
    previous: Set[str],
    official: Mapping[str, Set[str]],
) -> str:
    """A move needs a permanent homepage hop, earlier corroboration and one shared item.

    Official website listings associate hosts with an entity, not necessarily with
    the same property. Even a corroborated candidate keeps its own sample and score.
    """
    if stage not in {"page", "rules"} or status not in {301, 302, 303, 307, 308}:
        raise ValueError("not a redirect")
    if target is not None and not distinct_sites(source, target):
        raise ValueError("not an external site")
    if stage == "rules":
        return "policy_route"
    if status not in {301, 308}:
        return "temporary_route"
    if not target:
        return "permanent_route"
    if previous - {target}:
        return "conflicting_routes"
    first, second = official.get(source), official.get(target)
    if first and second:
        if first != second or len(first) != 1:
            return "ambiguous_identity"
        if target in previous:
            return "migration_candidate"
    return "permanent_route"
