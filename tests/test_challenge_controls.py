"""Offline: published operator evidence and failure cases through the HTTP client."""

import json
from pathlib import Path
from typing import Any

import httpx
import pytest

from web_openness.browser_policy import BrowserPolicy
from web_openness.client import MAX_STORED_HEADER_CHARS
from web_openness.config import ScanConfig
from web_openness.models import DomainSnapshot
from web_openness.pipeline import Scanner
from web_openness.probes import (
    BrowserProbe,
    HomepageProbe,
    MetadataProbe,
    PageSignalsProbe,
    PreservationProbe,
    ResponseProbe,
    RobotsProbe,
    WellKnownProbe,
)

ROOT = Path(__file__).resolve().parents[1]
CASES = json.loads((ROOT / "validation/challenge-operators.json").read_text())["cases"]
FIELD = "infrastructure.challenge_response"


async def scan(response: httpx.Response) -> DomainSnapshot:
    def respond(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            return httpx.Response(404)
        return response

    result = await Scanner(
        ScanConfig(request_delay_seconds=0),
        probes=(RobotsProbe(), HomepageProbe(), ResponseProbe()),
        transport=httpx.MockTransport(respond),
    ).scan("example.org")
    assert result.request_count == 2 and not result.errors
    return result


@pytest.mark.parametrize("case", CASES, ids=[row["case"] for row in CASES])
async def test_independent_operator_response(case: dict[str, Any]) -> None:
    result = await scan(httpx.Response(case["status"], headers=case["headers"]))
    finding = result.observations[FIELD]
    if case.get("scope") == "aws_waf_only":
        # Only the end of the alphabetized panel is visible. Do not infer
        # a Cloudflare negative; either value leaves the AWS conclusion intact.
        assert case["status"] == 200 and case["label"] is None
        left, right = case["adjacent_response_names"]
        assert left.lower() < "x-amzn-waf-action" < right.lower()
        assert finding.value is None or finding.value["provider"] != "aws_waf"
        assert result.observations["infrastructure.waf"].value == []
        other = await scan(httpx.Response(200, headers={"cf-mitigated": "challenge"}))
        assert other.observations["infrastructure.waf"].value == []
        assert other.observations[FIELD].value["provider"] == "cloudflare"
    else:
        assert finding.value == case["label"] and finding.outcome == "observed"
        assert [(e.source_url, e.http_status) for e in finding.evidence] == [
            ("https://example.org/", case["status"])
        ]


@pytest.mark.parametrize(
    "name,values,status,expected",
    [
        ("CF-Mitigated", ["challenge", "CHALLENGE"], 200, "challenge"),
        ("X-Amzn-Waf-Action", ["captcha", "CAPTCHA"], 405, "captcha"),
        ("X-Amzn-Waf-Action", ["challenge", "captcha"], 202, None),
        ("CF-Mitigated", ["challenge", "other"], 403, None),
        ("CF-Mitigated", ["challenge".ljust(MAX_STORED_HEADER_CHARS) + "other"], 403, None),
    ],
)
async def test_repeated_or_cut_off_action(
    name: str, values: list[str], status: int, expected: str | None
) -> None:
    result = await scan(httpx.Response(status, headers=[(name, value) for value in values]))
    finding = result.observations[FIELD]
    assert (finding.value and finding.value["type"]) == expected
    assert finding.outcome == ("observed" if expected else "error")


@pytest.mark.parametrize(
    "status,headers",
    [(200, {"cf-mitigated": "challenge"}), (202, {"x-amzn-waf-action": "challenge"})],
)
async def test_success_status_interstitial_is_not_publisher_html(
    status: int, headers: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    def respond(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            return httpx.Response(404)
        return httpx.Response(
            status,
            headers={**headers, "ETag": '"test"'},
            html='<meta name="robots" content="noindex"><a href="/mcp">MCP</a>',
        )

    monkeypatch.setattr("web_openness.probes.browser.run_browser_worker", pytest.fail)
    result = await Scanner(
        ScanConfig(
            request_delay_seconds=0,
            browser_policy=BrowserPolicy(enabled=True),
            cache_validation_enabled=True,
        ),
        probes=(
            RobotsProbe(),
            HomepageProbe(),
            ResponseProbe(),
            MetadataProbe(),
            PageSignalsProbe(),
            WellKnownProbe(),
            BrowserProbe(),
            PreservationProbe(),
        ),
        transport=httpx.MockTransport(respond),
    ).scan("example.org")
    assert result.request_count == 2 and not result.errors
    values = result.observations
    assert values[FIELD].value["type"] == "challenge"
    assert values["human.homepage_status"].value == status
    assert values["human.http_access_disposition"].value == "reachable"
    for field in (
        "crawler.page_directives",
        "metadata.llms_txt_exists",
        "agent.mcp",
        "metadata.feeds",
        "human.paywall_detected",
        "economic.subscription_required",
        "browser.navigation",
        "preservation.cache_behavior",
    ):
        assert values[field].outcome == "skipped" and values[field].value is None


@pytest.mark.parametrize("status", [200, 404, 410])
async def test_challenged_robots_never_authorize_followup(status: int) -> None:
    def respond(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/robots.txt"
        return httpx.Response(
            status, headers={"cf-mitigated": "challenge"}, text="User-agent: *\nAllow: /"
        )

    result = await Scanner(
        ScanConfig(request_delay_seconds=0),
        probes=(RobotsProbe(), HomepageProbe(), ResponseProbe()),
        transport=httpx.MockTransport(respond),
    ).scan("example.org")
    assert result.request_count == 1 and not result.errors
    values = result.observations
    assert values["crawler.robots_status"].value == status
    assert values["crawler.declared_path_policies"].value is None
    assert values["human.homepage_status"].outcome == "skipped"
    assert values[FIELD].value == {"provider": "cloudflare", "type": "challenge"}
    assert [e.source_url for e in values[FIELD].evidence] == ["https://example.org/robots.txt"]
