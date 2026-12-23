"""Check historical CCBot evidence independently of live policy, browser and follow-ups."""

import hashlib
import json
from importlib import import_module
from pathlib import Path
from types import ModuleType
from typing import Never

import pytest

HOST = "example.org"
PAGE = '<article><p>Private words.</p></article><meta name="robots" content="noindex">'
RULES = "User-agent: *\nDisallow: /"
REUSE = "crawler.reuse_declarations"


@pytest.fixture
def archive(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1]))
    module = import_module("scripts.archive_evidence")

    def unexpected(*args: object, **kwargs: object) -> Never:
        pytest.fail("archive assessment cannot request a URL or a browser observation")

    monkeypatch.setattr(module.matrix.pilot_followup, "candidates", unexpected)
    monkeypatch.setattr(module.matrix, "browser_result", unexpected)
    monkeypatch.setattr("web_openness.client.SiteClient.get", unexpected)
    return module


def receipt(
    text: str, *, rules: bool = False, status: int = 200, headers: dict[str, str] | None = None
) -> dict[str, object]:
    return dict(
        url="https://example.org/" + ("robots.txt" if rules else ""),
        at="2026-11-01T00:00:00Z" if rules else "2026-11-03T00:00:00Z",
        status=status,
        error=None,
        truncated=False,
        text=text,
        sha256=hashlib.sha256(text.encode()).hexdigest() if text else None,
        headers={"content-type": "text/plain" if rules else "text/html", **(headers or {})},
        cookie_names=[],
        robots_tags=[],
    )


@pytest.mark.parametrize(
    "rules",
    [
        None,
        receipt("Unavailable", rules=True, status=403),
        receipt("Not rules", rules=True),
    ],
)
async def test_archived_html_does_not_need_a_contemporaneous_policy(
    archive: ModuleType, rules: dict[str, object] | None
) -> None:
    data = await archive.assess(HOST, rules, receipt(PAGE))
    cells = data["cells"]
    assert cells["crawler.page_directives"]["value"]["meta"]["robots"] == ["noindex"]
    assert cells["human.article_evidence"]["value"]["prose"] == "short"
    assert not {"crawler.purpose_policies", REUSE}.intersection(cells)
    assert {v["source"] for v in cells.values()} == {"page"}
    assert data["rules_status"] == (rules["status"] if rules else None)


async def test_different_dates_exclusion_and_content_are_not_a_live_pair(
    archive: ModuleType,
) -> None:
    rules, page = receipt(RULES, rules=True), receipt(PAGE)
    data = await archive.assess(HOST, rules, page)
    assert data["rules_at"] == rules["at"] != data["page_at"] == page["at"]
    cells = data["cells"]
    assert cells["crawler.purpose_policies"]["value"]["ai_training"]["allowed"] == []
    assert cells["crawler.purpose_policies"]["source"] == "rules"
    assert cells["human.article_evidence"]["source"] == "page"
    assert cells[REUSE]["status"] == "no_evidence"
    assert set(cells) <= set(archive.matrix.KEYS)
    assert not {
        "human.http_access_disposition",
        "human.rate_limited",
        "human.rendered_gates",
        "agent.webmcp_runtime",
        "agent.tollbit_gateway",
        "crawler.browser_http_difference",
        "crawler.work_policy_delta",
        "agent.api_operations",
    }.intersection(cells)


async def test_positive_declarations_survive_without_the_other_capture(archive: ModuleType) -> None:
    rules = receipt(RULES + "\nLicense: https://example.org/terms", rules=True)
    page = receipt(PAGE, headers={"tdm-reservation": "1"})
    for records, names in (
        ((rules, None), {"rules"}),
        ((None, page), {"page"}),
        ((rules, page), {"rules", "page"}),
    ):
        cell = (await archive.assess(HOST, *records))["cells"][REUSE]
        assert cell["status"] == "observed" and set(cell["value"]) == names
    assert (await archive.assess(HOST, None, None))["cells"] == {}
    assert REUSE not in (await archive.assess(HOST, receipt(RULES, rules=True), None))["cells"]


@pytest.mark.parametrize(
    "page",
    [
        receipt("<title>Client Challenge</title>"),
        receipt(
            "<title>Making sure you're not a bot!</title>"
            '<script id=anubis_challenge type=application/json>{"challenge":{"id":"x"},'
            '"rules":{"algorithm":"test"}}</script>'
            "<body><h1>Making sure you&#8217;re not a bot!</h1>"
            "<script type=module id=anubis-main "
            "src=/.within.website/x/cmd/anubis/static/js/main.mjs></script></body>"
        ),
        receipt(PAGE, status=403),
        {**receipt(PAGE), "truncated": True},
        receipt(PAGE, headers={"cf-mitigated": "challenge"}),
    ],
)
async def test_partial_or_challenged_body_is_not_evidence_of_no_paywall(
    archive: ModuleType, page: dict[str, object]
) -> None:
    row = await archive.assess(HOST, receipt(RULES, rules=True), page)
    assert row["page_status"] == page["status"]
    assert not {"human.paywall_detected", "agent.webmcp_forms", REUSE}.intersection(row["cells"])
    headers = page["headers"]
    assert isinstance(headers, dict)
    if "cf-mitigated" in headers:
        assert row["cells"]["infrastructure.challenge_response"]["status"] == "observed"


async def test_no_raw_urls_names_or_content_in_cells(archive: ModuleType) -> None:
    rules = receipt(
        RULES + "\nUser-agent: Hidden (+https://example.org/hidden)\nCrawl-delay: 5"
        "\nSitemap: https://example.org/hidden.xml",
        rules=True,
    )
    page = receipt(
        PAGE + '<link rel="license" href="/hidden"><a href="/openapi.json">API</a>'
        '<form toolname="searchHidden" tooldescription="hidden"></form>'
    )
    data = await archive.assess(HOST, rules, page)
    assert data["cells"]["agent.tool_capabilities"]["value"]["forms"] == {"search": 1}
    assert "agent.openapi" not in data["cells"]
    for private in ("https:", "hidden", "private words", "openapi.json"):
        assert private not in json.dumps(data).lower()


@pytest.mark.parametrize(
    "change",
    [
        {"url": "https://www.example.org/"},
        {"url": "https://example.org/work"},
        {"url": "http://example.org/"},
        {"at": "2026-11-11"},
        {"text": "tampered"},
    ],
)
async def test_only_exact_verified_capture_accepted(
    archive: ModuleType, change: dict[str, str]
) -> None:
    with pytest.raises(ValueError):
        await archive.assess(HOST, None, {**receipt(PAGE), **change})
    with pytest.raises(ValueError):
        await archive.assess(HOST, {**receipt(RULES, rules=True), **change}, None)
