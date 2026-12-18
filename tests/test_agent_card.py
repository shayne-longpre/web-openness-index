"""Reduced public card shapes. Original operator metadata is never needed at test time."""

import json

import pytest

from web_openness.agent_card import MAX_CARD_BYTES, parse_agent_card

URL = "https://agent.example.org/a2a"
BASE = {
    "name": "Demo",
    "version": "0.1.0",
    "description": "An operator's description, not a capability test.",
    "defaultInputModes": ["text/plain"],
    "defaultOutputModes": ["text/plain"],
    "capabilities": {},
    "securitySchemes": {},
}
INTERFACE = {"protocolBinding": "HTTP+JSON", "protocolVersion": "1.0", "url": URL}


def skills(n: int) -> list[dict[str, object]]:
    return [{"id": str(i), "name": "A", "description": "B", "tags": ["demo"]} for i in range(n)]


# https://agent.tonywood.org/.well-known/agent-card.json
LEGACY = {**BASE, "protocolVersion": "0.3.0", "url": URL, "skills": skills(7), "security": []}
# https://github.com/NovaLux12/agent-card/blob/main/agent-card.json
CURRENT = {
    **BASE,
    "supportedInterfaces": [INTERFACE, {**INTERFACE, "url": URL + "/other"}],
    "skills": skills(4),
    "capabilities": {"extendedAgentCard": False},
}


@pytest.mark.parametrize(
    "card,format_,n,extended", [(LEGACY, "a2a_0_3", 7, None), (CURRENT, "a2a_1_0", 4, False)]
)
def test_operator_card_shapes(
    card: dict[str, object], format_: str, n: int, extended: bool | None
) -> None:
    assert parse_agent_card(json.dumps(card).encode()) == {
        "format": format_,
        "skills": n,
        "security_schemes": 0,
        "security_alternatives": 0,
        "skills_with_security": 0,
        "extended_card": extended,
    }


def test_protolabs_template_card_does_not_copy_global_security_to_skills() -> None:
    # https://protolabsai.github.io/protoAgent/reference/agent-card.html
    card = {
        **CURRENT,
        "capabilities": {"streaming": True},
        "securitySchemes": {"key": {"apiKeySecurityScheme": {"location": "header", "name": "X"}}},
        "securityRequirements": [{"schemes": {"key": {}}}],
        "skills": skills(1),
    }
    assert parse_agent_card(json.dumps(card).encode()) == {
        "format": "a2a_1_0",
        "skills": 1,
        "security_schemes": 1,
        "security_alternatives": 1,
        "skills_with_security": 0,
        "extended_card": None,
    }


def test_only_explicit_security_counts_no_names_scopes_or_endpoints() -> None:
    # https://a2a-protocol.org/v0.3.0/specification/
    # https://a2a-protocol.org/latest/definitions/
    legacy = {
        **LEGACY,
        "securitySchemes": {"opaque": {"type": "http", "scheme": "bearer"}},
        "security": [{"opaque": []}],
        "supportsAuthenticatedExtendedCard": True,
        "skills": [*skills(1), {**skills(2)[1], "security": [{"opaque": []}]}],
    }
    rule = {"schemes": {"opaque": {"list": ["private-scope"]}}}
    current = {
        **CURRENT,
        "securitySchemes": {"opaque": {"oauth2SecurityScheme": {"flows": {}}}},
        "securityRequirements": [rule, {}],
        "capabilities": {"extendedAgentCard": True},
        "skills": [*skills(1), {**skills(2)[1], "securityRequirements": [rule]}],
    }
    for card, format_ in ((legacy, "a2a_0_3"), (current, "a2a_1_0")):
        assert parse_agent_card(json.dumps(card).encode()) == {
            "format": format_,
            "skills": 2,
            "security_schemes": 1,
            "security_alternatives": 1,
            "skills_with_security": 1,
            "extended_card": True,
        }


@pytest.mark.parametrize(
    "card",
    [
        {"name": "server", "version": "1", "remotes": [], "tools": []},
        {"name": "index", "skills": skills(1)},
        {**LEGACY, "protocolVersion": "1.0"},
        {**LEGACY, "url": "https://["},
        {**LEGACY, "url": "javascript:alert(1)"},
        {**LEGACY, "skills": skills(1) * 2},
        {**LEGACY, "security": [{"undeclared": []}]},
        {**CURRENT, "security": []},
        {**CURRENT, "securityRequirements": [{"apiKey": []}]},
        {**CURRENT, "securitySchemes": {"k": {"type": "apiKey"}}},
        {**CURRENT, "skills": ["chat"]},
        {**CURRENT, "supportedInterfaces": []},
        {**CURRENT, "supportedInterfaces": [{**INTERFACE, "protocolVersion": "2.0"}]},
        {**CURRENT, "capabilities": {"extendedAgentCard": "false"}},
    ],
)
def test_unrelated_documents_and_ambiguous_cards_return_unknown(card: object) -> None:
    assert parse_agent_card(json.dumps(card).encode()) is None


def test_reject_duplicate_keys_invalid_or_oversized_json() -> None:
    body = json.dumps(LEGACY).encode()
    for raw in (
        body[:-1] + b',"skills":[]}',
        body[:-1] + b',"x":NaN}',
        body[:-1],
        b"\xff",
        b"[" * 2_000,
        b" " * MAX_CARD_BYTES + body,
    ):
        assert parse_agent_card(raw) is None
