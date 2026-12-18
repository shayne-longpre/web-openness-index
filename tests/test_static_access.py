"""Run the actual HTTP collector on strictly bounded mock responses."""

import httpx
import pytest

from web_openness.config import ScanConfig
from web_openness.models import Observation
from web_openness.pipeline import Scanner
from web_openness.probes import HomepageProbe, MetadataProbe, RobotsProbe
from web_openness.probes.static_access import StaticAccessProbe

RULES = "User-agent: *\nDisallow: /private\nLicense: https://publisher.test/rsl.xml"


async def collect(
    response: httpx.Response, path: str = "/news", limit: int = 10_000
) -> dict[str, Observation]:
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.url.path)
        if len(seen) == 1:
            return httpx.Response(200, text=RULES)
        return response

    snapshot = await Scanner(
        ScanConfig(
            page_mode=True,
            request_delay_seconds=0,
            request_budget=2,
            max_response_bytes=limit,
            transient_retry_limit=0,
            politeness_db_path=None,
        ),
        probes=(RobotsProbe(), HomepageProbe(), MetadataProbe(), StaticAccessProbe()),
        transport=httpx.MockTransport(handler),
    ).scan("https://publisher.test" + path)
    assert seen == (["/robots.txt"] if path == "/private" else ["/robots.txt", path])
    assert not any(e.probe == "static_access" for e in snapshot.errors)
    return snapshot.observations


@pytest.mark.asyncio
async def test_mintlify_headers_on_langchain_docs() -> None:
    # Dec 17 capture, reduced to relations. No live endpoints.
    header = (
        '</app.css>; rel=preload, </llms.txt>; rel="llms-txt", '
        '</llms-full.txt>; rel="llms-full-txt", </.well-known/api-catalog>; rel=api-catalog, '
        '</.well-known/mcp/server-card.json>; rel="mcp-server-card", '
        '</.well-known/agent-card.json>; rel="agent-card", '
        "</.well-known/agent-skills/index.json>; rel=agent-skills, "
        '</index.md>; rel=alternate; type="text/markdown"'
    )
    obs = await collect(httpx.Response(200, html="<html>Docs</html>", headers={"Link": header}))
    assert obs["agent.access_declarations"].value["discovery"] == [
        "agent_card",
        "api_catalog",
        "llms_bundle",
        "llms_guide",
        "markdown_alternate",
        "mcp_descriptor",
        "skills_index",
    ]
    assert obs["agent.mcp"].value == ["https://publisher.test/.well-known/mcp/server-card.json"]
    assert obs["agent.agent_card"].value == ["https://publisher.test/.well-known/agent-card.json"]
    assert len(obs["agent.interface_links"].value) == 4


@pytest.mark.asyncio
@pytest.mark.parametrize("status", [401, 402, 403, 429])
async def test_non_html_headers_are_not_readable_articles(status: int) -> None:
    headers = {
        "WWW-Authenticate": 'Bearer resource_metadata="https://id.test/resource"',
        "Crawler-Price": "USD 0.01",
        "Content-Usage": "train-ai=n",
    }
    obs = await collect(
        httpx.Response(status, html='<form toolname="a" tooldescription="b">', headers=headers)
    )
    assert obs["human.article_evidence"].value is None
    agent = obs["agent.access_declarations"].value
    if status in (401, 402):
        assert agent["discovery"] == ["oauth_resource"] and agent["incomplete"]
    else:
        assert agent is None
    terms = {"license_hints": ["robots_license"]}
    assert obs["crawler.reuse_declarations"].value == (
        dict(terms, crawler_price_usd="0.01") if status == 402 else terms
    )


@pytest.mark.asyncio
async def test_no_evidence_is_not_used_for_skipped_or_incomplete_pages() -> None:
    for path, response, expected in (
        ("/private", httpx.Response(200, html="ok"), "skipped"),
        ("/", httpx.Response(200, html="a" * 500), "error"),
        ("/", httpx.Response(200, html="ok", headers={"cf-mitigated": "challenge"}), "error"),
    ):
        obs = await collect(response, path, limit=100)
        for key in ("agent.access_declarations", "human.article_evidence"):
            assert obs[key].outcome == expected and obs[key].value is None
        reuse = obs["crawler.reuse_declarations"]
        assert reuse.value == {"license_hints": ["robots_license"]}
        assert [e.source_url for e in reuse.evidence] == ["https://publisher.test/robots.txt"]


@pytest.mark.asyncio
async def test_advertising_is_separate_from_reader_use_and_link_text() -> None:
    html = (
        "<article><h1>Report</h1><p>Some text</p></article>"
        '<a href="/topics/mcp">MCP server card</a>'
        '<template><form toolname="q" tooldescription="find"></form></template>'
    )
    obs = await collect(httpx.Response(200, html=html, headers={"Content-Usage": "train-ai=n"}))
    assert obs["agent.access_declarations"].outcome == "no_evidence"
    assert obs["agent.mcp"].value == []
    assert obs["human.article_evidence"].value["prose"] == "short"
    assert obs["crawler.reuse_declarations"].value["content_usage"] == {
        "header": {"train-ai": ["n"]}
    }


@pytest.mark.asyncio
async def test_fragment_preview_rules_never_become_whole_page_rules() -> None:
    html = (
        '<meta name="bingbot" content="nocache, follow">'
        '<section data-nosnippet="false">Only this section</section>'
        "<div data-nosnippet>Advertisement</div>"
        "<template><span data-nosnippet>Not active</span></template>"
        "<p data-nosnippet>Unsupported element</p>"
    )
    obs = await collect(httpx.Response(200, html=html))
    assert obs["crawler.page_directives"].value == {
        "meta": {"bingbot": ["follow", "nocache"]},
        "element": {"data-nosnippet": ["div", "section"]},
    }


@pytest.mark.asyncio
async def test_selected_card_only_not_endpoint_or_skills() -> None:
    card = {
        "protocolVersion": "0.3.0",
        "name": "Agent",
        "description": "Demo",
        "version": "1",
        "url": "https://elsewhere.test/a2a",
        "capabilities": {},
        "defaultInputModes": ["text/plain"],
        "defaultOutputModes": ["text/plain"],
        "skills": [{"id": "q", "name": "Find", "description": "Read", "tags": ["a"]}],
    }
    path = "/.well-known/agent-card.json"
    obs = await collect(httpx.Response(200, json=card), path)
    found = obs["agent.access_declarations"]
    assert found.value["a2a_card"]["skills"] == 1
    assert "elsewhere" not in found.model_dump_json()
    assert obs["human.article_evidence"].value is None
    for status, body in [(200, {"skills": []}), (403, card)]:
        obs = await collect(httpx.Response(status, json=body), path)
        assert obs["agent.access_declarations"].value is None


@pytest.mark.asyncio
async def test_no_article_evidence_when_markup_cannot_be_read() -> None:
    response = httpx.Response(200, html="<article>" + ("a" * 500_001) + "</article>")
    obs = await collect(response, limit=600_000)
    assert obs["human.article_evidence"].outcome == "error"
    assert obs["agent.access_declarations"].outcome == "error"
    assert obs["crawler.reuse_declarations"].value == {"license_hints": ["robots_license"]}


@pytest.mark.asyncio
async def test_payment_response_offers_another_route_not_a_price_or_an_article() -> None:
    # Reduced Telegraph 402. A plain-text help link and an MCP card, not a live service.
    links = (
        "</.well-known/ard.json>; rel=ard, "
        '</.well-known/ai-catalog.json>; rel=describedby; type="application/ai-catalog+json", '
        '</mcp/server-card>; rel=service-desc; type="application/mcp-server-card+json", '
        '</auth.md>; rel=help; type="text/markdown"'
    )
    body = '<a href="https://docs.tollbit.com/docs/cli">Guide</a><a href="https://app.tollbit.com/">App</a>'
    for html, expected in (
        (body, True),
        (body.replace("app.tollbit.com", "app.tollbit.com.evil.test"), False),
    ):
        obs = await collect(httpx.Response(402, html=html, headers={"link": links}))
        terms = obs["crawler.reuse_declarations"].value
        assert (terms.get("payment_page_links") == "tollbit") is expected
        assert "crawler_price_usd" not in terms
        agent = obs["agent.access_declarations"].value
        assert agent["discovery"] == [
            "agent_manifest",
            "ai_catalog",
            "auth_guide",
            "mcp_descriptor",
        ]
        assert agent["incomplete"] and agent["webmcp_forms"] is None
        assert obs["human.article_evidence"].value is None
    obs = await collect(httpx.Response(200, html=body))
    assert "payment_page_links" not in obs["crawler.reuse_declarations"].value
