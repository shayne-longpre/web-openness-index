"""Offline machine discovery: historical replays and labeled URL controls."""

import hashlib
import json
from pathlib import Path

import httpx
import pytest

from web_openness.config import ScanConfig
from web_openness.models import Confidence, Observation, ObservationOutcome
from web_openness.pipeline import Scanner
from web_openness.probes import HomepageProbe, MetadataProbe, OpenAPIProbe, RobotsProbe

ROOT = Path(__file__).resolve().parents[1]
CAPTURES = ROOT / "data/validation"


@pytest.mark.skipif(
    not (CAPTURES / "catalog-specs/capture.json").exists(), reason="private source HTML required"
)
@pytest.mark.parametrize("name", ["ask-earth", "flow-data", "vike", "domain-data"])
async def test_complete_openapi_panel_matches_reviewed_websites(name: str) -> None:
    """Visit the same advertised descriptions, including the 404; no HTTP fallback."""
    labels = json.loads((ROOT / "validation/labels-2026-11-29-specs.json").read_text())["labels"]
    row = next(label for label in labels if label["case"] == name)
    folder = "catalog-specs-extra" if name in {"flow-data", "vike"} else "catalog-specs"
    inputs = json.loads((CAPTURES / folder / f"{name}-inputs.json").read_text())
    expected_urls = [r["requested_url"] for r in inputs]
    queue = iter(inputs)

    def respond(request: httpx.Request) -> httpx.Response:
        item = next(queue)
        assert str(request.url) == item["requested_url"] == item["final_url"]
        assert not item["error"] and not item["truncated"]
        body = item["text"].encode()
        assert hashlib.sha256(body).hexdigest() == item["sha256"]
        headers = {k: v for k, v in item["headers"].items() if k in {"content-type", "link"}}
        return httpx.Response(item["status"], headers=headers, content=body)

    result = await Scanner(
        ScanConfig(page_mode=True, request_delay_seconds=0, politeness_db_path=None),
        probes=(RobotsProbe(), HomepageProbe(), MetadataProbe(), OpenAPIProbe()),
        transport=httpx.MockTransport(respond),
    ).scan(expected_urls[1])
    assert not result.errors
    assert [r.requested_url for r in result.requests] == expected_urls
    observed = result.observations[row["signal"]]
    assert observed.outcome.value == row["expected_outcome"]
    assert observed.value == row["expected_value"]


async def _scan(
    html: str,
    *,
    link: str = "",
    spec: str | None = None,
    spec_response: httpx.Response | None = None,
) -> dict[str, Observation]:
    calls = []

    def respond(request: httpx.Request) -> httpx.Response:
        calls.append(str(request.url))
        if request.url.path == "/robots.txt":
            return httpx.Response(200, text="User-agent: *\nDisallow: /private")
        if request.url.path == "/":
            return httpx.Response(200, html=html, headers={"Link": link})
        assert request.url.path == spec
        if spec_response is not None:
            return spec_response
        return httpx.Response(
            200,
            json={
                "openapi": "3.1.0",
                "info": {"title": "Example", "version": "1"},
                "paths": {"/should-not-call": {"$ref": "https://elsewhere.example/paths"}},
            },
        )

    result = await Scanner(
        ScanConfig(request_delay_seconds=0, request_budget=4, politeness_db_path=None),
        probes=(RobotsProbe(), HomepageProbe(), MetadataProbe(), OpenAPIProbe()),
        transport=httpx.MockTransport(respond),
    ).scan("example.org")
    expected = ["/robots.txt", "/"] + ([spec] if spec else [])
    assert calls == ["https://example.org" + path for path in expected]
    assert not result.errors
    return result.observations


async def test_captured_kasada_discovery_header() -> None:
    # www.kasada.io, 2026-11-28. These are notices, not proof that any
    # interface works or that any particular bot defense is enabled.
    items = await _scan(
        "<html></html>",
        link='</auth.md>; rel="auth-md", '
        '</.well-known/agent-skills/index.json>; rel="agent-skills", '
        '</.well-known/api-catalog>; rel="api-catalog", '
        '</.well-known/oauth-protected-resource>; rel="oauth-protected-resource", '
        '</docs/api>; rel="service-doc"',
    )
    assert [item["rel"] for item in items["agent.interface_links"].value] == [
        ["auth-md"],
        ["agent-skills"],
        ["api-catalog"],
        ["oauth-protected-resource"],
        ["service-doc"],
    ]
    assert items["agent.oauth_metadata"].value == [
        "https://example.org/.well-known/oauth-protected-resource"
    ]
    assert items["agent.api_documentation"].value == ["https://example.org/docs/api"]
    assert items["agent.openapi"].outcome == ObservationOutcome.NO_EVIDENCE


async def test_captured_cloudflare_webmcp_is_not_a_remote_mcp_link() -> None:
    # Service links from www.cloudflare.com, 2026-11-28. Unrelated preloads omitted.
    items = await _scan(
        "<html></html>",
        link='<https://www.cloudflare.com/.well-known/api-catalog>; rel="api-catalog", '
        '<https://www.cloudflare.com/.well-known/agents.json>; rel="service-desc", '
        '<https://www.cloudflare.com/.well-known/webmcp.json>; rel="service-desc", '
        '<https://www.cloudflare.com/openapi.json>; rel="service-desc", '
        '<https://www.cloudflare.com/llms.txt>; rel="service-doc"',
    )
    assert len(items["agent.interface_links"].value) == 5
    assert items["agent.mcp"].value == items["agent.a2a"].value == []
    assert items["agent.openapi"].outcome == ObservationOutcome.SKIPPED  # other origin


@pytest.mark.parametrize(
    "target,keys",
    [
        # https://docs.stripe.com/mcp — the host itself is the endpoint.
        ("https://mcp.stripe.com", {"mcp"}),
        # https://developer.atlassian.com/cloud/rovo-mcp/
        ("https://mcp.atlassian.com/v2/mcp", {"mcp"}),
        # https://linear.app/docs/mcp — URL discovery does not establish read/write scopes.
        ("https://mcp.linear.app/mcp/readonly", {"mcp"}),
        # https://a2a-protocol.org/latest/specification/agent-card/ and /v0.2.3/specification/
        ("/.well-known/agent-card.json", {"a2a", "agent_card"}),
        ("/.well-known/agent.json", {"a2a", "agent_card"}),
        ("/.well-known/oauth-protected-resource", {"oauth_metadata"}),
        ("/.well-known/oauth-authorization-server", {"oauth_metadata"}),
        ("/.well-known/openid-configuration", {"oauth_metadata"}),
        # https://developers.google.com/identity/openid-connect/openid-connect
        ("https://accounts.google.com/.well-known/openid-configuration", {"oauth_metadata"}),
        # https://developers.google.com/identity/openid-connect/reference — sign-in, not discovery.
        ("https://accounts.google.com/o/oauth2/v2/auth", set()),
        # https://learn.microsoft.com/en-us/entra/identity-platform/access-tokens
        (
            "https://login.microsoftonline.com/common/v2.0/.well-known/openid-configuration",
            {"oauth_metadata"},
        ),
        ("/.well-known/mcp-server-card.json", {"mcp"}),
        ("/model-context-protocol", {"mcp"}),
        ("/graphql?from=/mcp#agent-card", {"graphql"}),
        ("/developers?redirect=/a2a", {"api_documentation"}),
        ("/mcpherson", set()),
        ("https://mcpherson.example.org", set()),
        ("/.well-known/agentless", set()),
        ("/a2about", set()),
        ("/redirect?target=https://mcp.stripe.com", set()),
    ],
)
async def test_links_are_candidates_not_confirmed_services(target: str, keys: set[str]) -> None:
    items = await _scan(f'<a href="{target}">Visit</a>')
    actual = {
        key.removeprefix("agent.")
        for key, item in items.items()
        if key.startswith("agent.") and key != "agent.interface_links" and item.value
    }
    assert actual == keys
    assert bool(items["agent.interface_links"].value) == bool(keys)
    for key in keys:
        assert items["agent." + key].confidence == Confidence.POSSIBLE


async def test_http_link_service_relations_are_not_html_or_arbitrary_assets() -> None:
    # Cloudflare's example: https://blog.cloudflare.com/agent-readiness/
    link = (
        '</.well-known/api-catalog>; rel="api-catalog", '
        '<guide,a>; title="A, <B>; v2"; REL="service-doc", '
        '</mcp>; rel=preload, </a2a>; rel=service-desc; anchor="https://other.example"'
    )
    items = await _scan('<base href="https://other.example/"><title>Docs</title>', link=link)
    assert items["agent.api_documentation"].value == ["https://example.org/guide,a"]
    assert [(item["tag"], item["url"]) for item in items["agent.interface_links"].value] == [
        ("header", "https://example.org/.well-known/api-catalog"),
        ("header", "https://example.org/guide,a"),
    ]
    assert items["agent.mcp"].value == items["agent.a2a"].value == []


async def test_one_typed_json_spec_beats_yaml_and_preserves_repeated_targets() -> None:
    items = await _scan(
        '<a href="/a/openapi.yaml">YAML</a><a rel="service-doc" href="/schema">Docs</a>'
        '<a href="/b/openapi.json">JSON</a>',
        link='</schema>; rel="service-desc"; type="application/openapi+json"',
        spec="/schema",
    )
    assert items["agent.openapi"].value == ["https://example.org/schema"]
    assert "https://example.org/schema" in items["agent.api_documentation"].value
    assert items["agent.openapi"].confidence == Confidence.CONFIRMED


async def test_header_descriptions_respect_origin_and_robots_rules() -> None:
    items = await _scan(
        "<html></html>",
        link='</private/openapi.json>; rel="service-desc", '
        '<https://other.example/openapi.json>; rel="service-desc"',
    )
    assert items["agent.openapi"].outcome == ObservationOutcome.SKIPPED


async def test_description_permission_uses_the_path_sent_over_http() -> None:
    items = await _scan('<a href="https://example.org/v1/../private/openapi.json">Spec</a>')
    assert items["agent.openapi"].outcome == ObservationOutcome.SKIPPED


@pytest.mark.parametrize("marker", ["challenge", "none, challenge"])
async def test_challenged_description_is_not_a_missing_api(marker: str) -> None:
    items = await _scan(
        '<a href="/openapi.json">Spec</a>',
        spec="/openapi.json",
        spec_response=httpx.Response(200, html="Verify", headers={"cf-mitigated": marker}),
    )
    assert items["agent.openapi"].outcome == ObservationOutcome.ERROR
    assert items["agent.openapi"].value is None


async def test_explicit_spec_type_does_not_require_a_conventional_filename() -> None:
    items = await _scan(
        '<link rel="preload" href="/not-discovery" type="application/openapi+json">'
        '<a type="application/vnd.oai.openapi+json" href="/public/schema">Download</a>',
        spec="/public/schema",
    )
    assert items["agent.openapi"].value == ["https://example.org/public/schema"]


async def test_yaml_description_with_mixed_case_extension_is_not_a_json_negative() -> None:
    items = await _scan(
        '<a href="/OpenAPI.Yaml">Specification</a>',
        spec="/OpenAPI.Yaml",
        spec_response=httpx.Response(200, text="---\ninfo: {title: Demo}"),
    )
    assert items["agent.openapi"].outcome == ObservationOutcome.ERROR


async def test_limits_do_not_fabricate_a_target_or_prove_absence() -> None:
    items = await _scan(
        '<a href="/graphql">API</a><a href="/openapi.json?' + ("a" * 4500) + '">Spec</a>'
    )
    assert items["agent.graphql"].outcome == ObservationOutcome.OBSERVED
    assert items["agent.openapi"].outcome == ObservationOutcome.SKIPPED
    assert items["agent.mcp"].outcome == ObservationOutcome.ERROR
    items = await _scan(
        "".join(f'<a href="/graphql/{i}">API</a>' for i in range(50))
        + '<a href="/mcp">Endpoint</a>'
    )
    assert items["agent.mcp"].outcome == ObservationOutcome.ERROR
    assert items["legal.policy_links"].outcome == ObservationOutcome.NO_EVIDENCE


async def test_repeated_navigation_does_not_hide_a_distinct_service() -> None:
    items = await _scan('<a href="/mcp">MCP</a>' * 70 + '<a href="/agent-card.json">Card</a>')
    assert items["agent.agent_card"].value == ["https://example.org/agent-card.json"]
    assert len(items["agent.interface_links"].value) == 2


async def test_same_site_compares_to_response_not_document_base() -> None:
    items = await _scan(
        '<base href="https://other.org/"><a href="/mcp">External</a>'
        '<a href="https://tools.example.org/mcp">Sibling</a>'
        '<a href="https://nonpublic.invalid/mcp">Unknown suffix</a>'
    )
    assert [x["same_site"] for x in items["agent.interface_links"].value] == [False, True, None]


async def test_assets_and_article_slugs_are_not_machine_interface_declarations() -> None:
    items = await _scan(
        '<link rel="canonical" href="/mcp"><link rel="preload" href="/agent-card.json">'
        '<link rel="stylesheet" href="/mcp/app.css"><a href="/mcp-launch-news">Article</a>'
        '<a href="/img/agent-card.svg">Image</a><a href="/posts/agent-card-explainer">News</a>'
        '<a href="/mcp/../about">About</a><a href="/mcp/diagram.svg">Image</a>'
        '<link rel="alternate" type="application/rss+xml" href="/mcp/feed.xml">'
    )
    assert items["agent.interface_links"].outcome == ObservationOutcome.NO_EVIDENCE
    assert items["metadata.feeds"].value == ["https://example.org/mcp/feed.xml"]


async def test_malformed_service_declaration_cannot_establish_absence() -> None:
    items = await _scan(
        '<link rel="service-desc" href="https://[broken/openapi.json"><a href="/mcp">Tools</a>'
    )
    assert items["agent.mcp"].value == ["https://example.org/mcp"]
    assert items["agent.agent_card"].outcome == ObservationOutcome.ERROR
    assert items["agent.openapi"].outcome == ObservationOutcome.SKIPPED


@pytest.mark.parametrize(
    "bad",
    [
        '</old>; title="unfinished, </mcp>; rel="service-doc"',
        "broken",
        "<https://[>; rel=service-doc",
    ],
)
async def test_broken_header_does_not_erase_html_or_turn_missing_links_into_absence(
    bad: str,
) -> None:
    items = await _scan('<a href="/mcp">MCP</a>', link=bad)
    assert items["agent.mcp"].value == ["https://example.org/mcp"]
    assert items["agent.agent_card"].outcome == ObservationOutcome.ERROR


async def test_invalid_large_json_number_does_not_erase_other_evidence() -> None:
    items = await _scan(
        '<script type="application/ld+json">{"id":' + "1" * 5000 + "}</script>"
        '<a href="/mcp">MCP</a>'
    )
    assert items["metadata.json_ld_types"].outcome == ObservationOutcome.ERROR
    assert items["agent.mcp"].value == ["https://example.org/mcp"]
