"""Recognize public A2A cards, not live skills, permissions or MCP server cards."""

from urllib.parse import urlsplit

from web_openness.agent_json import read_descriptor

MAX_CARD_BYTES = 256 * 1024
_LEGACY_TYPES = ("apiKey", "http", "oauth2", "openIdConnect", "mutualTLS")
_V1_TYPES = {
    "apiKeySecurityScheme",
    "httpAuthSecurityScheme",
    "oauth2SecurityScheme",
    "openIdConnectSecurityScheme",
    "mtlsSecurityScheme",
}


def _text(value: object) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _strings(value: object) -> bool:
    return isinstance(value, list) and all(map(_text, value))


def _scheme(data: object, modern: bool) -> bool:
    if not isinstance(data, dict):
        return False
    if not modern:
        return data.get("type") in _LEGACY_TYPES
    return len(data) == 1 and any(isinstance(data.get(k), dict) for k in _V1_TYPES)


def _endpoint(value: object) -> bool:
    if not isinstance(value, str) or any(c.isspace() for c in value):
        return False
    url = urlsplit(value)
    _ = url.port
    return url.scheme in ("http", "https") and bool(url.hostname) and url.username is None


def _interface(entry: object) -> bool:
    return (
        isinstance(entry, dict)
        and entry.get("protocolVersion") == "1.0"
        and _text(entry.get("protocolBinding"))
        and _endpoint(entry.get("url"))
    )


def _alternatives(data: dict[str, object], modern: bool, schemes: dict[str, object]) -> int:
    """Count explicitly named alternatives, not required credentials or inherited rules."""
    key, other = (
        ("securityRequirements", "security") if modern else ("security", "securityRequirements")
    )
    rules = data.get(key, [])
    if other in data or "security_requirements" in data or not isinstance(rules, list):
        raise ValueError("unsupported security requirements")
    count = 0
    for rule in rules:
        if not isinstance(rule, dict) or (modern and rule.keys() - {"schemes"}):
            raise ValueError("invalid security alternative")
        entries = rule.get("schemes", {}) if modern else rule
        if not isinstance(entries, dict):
            raise ValueError("invalid schemes")
        for name, scopes in entries.items():
            if modern:
                if not isinstance(scopes, dict) or scopes.keys() - {"list"}:
                    raise ValueError("invalid scope list")
                scopes = scopes.get("list", [])
            if name not in schemes or not _strings(scopes):
                raise ValueError("bad scheme reference")
        count += bool(entries)
    return count


def parse_agent_card(body: bytes) -> dict[str, object] | None:
    """Return only counts and fixed labels. Unknown/ambiguous shapes are not negative evidence."""
    if len(body) > MAX_CARD_BYTES:
        return None
    try:
        card = read_descriptor(body)
        if not isinstance(card, dict) or not all(
            _text(card.get(k)) for k in ("name", "version", "description")
        ):
            return None
        if not all(_strings(card.get(k)) for k in ("defaultInputModes", "defaultOutputModes")):
            return None
        caps = card.get("capabilities")
        if not isinstance(caps, dict) or "extended_agent_card" in caps:
            return None
        modern = "supportedInterfaces" in card
        if modern:
            interfaces = card["supportedInterfaces"]
            if (
                not isinstance(interfaces, list)
                or not interfaces
                or not all(map(_interface, interfaces))
            ):
                return None
            if "supportsAuthenticatedExtendedCard" in card or "protocolVersion" in card:
                return None
            extended = caps.get("extendedAgentCard")
        else:
            if card.get("protocolVersion") not in ("0.3", "0.3.0"):
                return None
            if not _endpoint(card.get("url")) or "extendedAgentCard" in caps:
                return None
            extended = card.get("supportsAuthenticatedExtendedCard")
        if extended is not None and not isinstance(extended, bool):
            return None
        schemes = card.get("securitySchemes", {})
        if not isinstance(schemes, dict) or "security_schemes" in card:
            return None
        if any(not name.strip() or not _scheme(s, modern) for name, s in schemes.items()):
            return None
        skills = card.get("skills")
        if not isinstance(skills, list):
            return None
        seen = set()
        secured = 0
        for skill in skills:
            if not isinstance(skill, dict) or not all(
                _text(skill.get(k)) for k in ("id", "name", "description")
            ):
                return None
            if skill["id"] in seen or not _strings(skill.get("tags")):
                return None
            seen.add(skill["id"])
            secured += bool(_alternatives(skill, modern, schemes))
        return {
            "format": "a2a_1_0" if modern else "a2a_0_3",
            "skills": len(skills),
            "security_schemes": len(schemes),
            "security_alternatives": _alternatives(card, modern, schemes),
            "skills_with_security": secured,
            "extended_card": extended,
        }
    except (ValueError, RecursionError):
        return None
