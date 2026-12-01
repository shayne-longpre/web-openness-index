import json
from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest

from web_openness.client import FetchResult, SiteClient
from web_openness.config import ScanConfig
from web_openness.models import Confidence, ObservationOutcome, RequestRecord
from web_openness.probes.base import ProbeContext
from web_openness.probes.response import ResponseProbe


def _context(
    status: int | None,
    headers: dict[str, str],
    *,
    error: str | None = None,
    cookie_names: tuple[str, ...] = (),
) -> ProbeContext:
    config = ScanConfig(request_delay_seconds=0)
    context = ProbeContext(
        domain="example.org",
        origin="https://example.org",
        config=config,
        client=SiteClient(config),
    )
    record = RequestRecord(
        requested_url="https://example.org/",
        final_url="https://example.org/",
        started_at=datetime.now(UTC),
        elapsed_ms=1,
        status_code=status,
        response_bytes=0,
    )
    context.shared["homepage_response"] = FetchResult(
        requested_url="https://example.org/",
        final_url="https://example.org/",
        status_code=status,
        headers=headers,
        body=b"",
        truncated=False,
        error=error,
        evidence=record,
        http_version="HTTP/2",
        cookie_names=cookie_names,
    )
    return context


@pytest.mark.asyncio
async def test_replay_public_status_and_scheme_inputs() -> None:
    """Repeat the captured final-response checks without any network or private bodies."""
    path = Path(__file__).resolve().parents[1] / "validation/labels-2026-11-29-disposition.json"
    data = json.loads(path.read_text())
    for case, row in data["sources"].items():
        if row["requested_url"].endswith("/robots.txt"):
            continue  # A policy stop is not a final page response.
        headers = {"www-authenticate": row["auth_scheme"]} if row["auth_scheme"] else {}
        values = await ResponseProbe().collect(_context(row["status"], headers))
        for label in data["labels"]:
            if label["case"] == case:
                found = values[label["signal"]]
                assert (found.outcome.value, found.value) == (
                    label["expected_outcome"],
                    label["expected_value"],
                ), (case, label["signal"])


@pytest.mark.asyncio
async def test_classifies_protocol_security_cache_and_cdn_hints() -> None:
    values = await ResponseProbe().collect(
        _context(
            200,
            {
                "cache-control": "public, max-age=60",
                "cf-ray": "test-SFO",
                "content-security-policy": "default-src 'self'",
                "server": "cloudflare",
                "strict-transport-security": "max-age=31536000",
            },
        )
    )

    assert values["network.http_version"].value == "HTTP/2"
    assert values["human.http_access_disposition"].value == "reachable"
    assert values["infrastructure.cdn_hints"].value == ["cloudflare"]
    assert values["infrastructure.cdn_hints"].confidence == Confidence.LIKELY
    assert values["infrastructure.cdn"].value == ["cloudflare"]
    assert values["infrastructure.waf"].value == []
    assert values["infrastructure.waf"].confidence == Confidence.NO_EVIDENCE
    assert values["preservation.cache_header_hints"].value == {
        "cache-control": "public, max-age=60"
    }
    assert "preservation.cache_behavior" not in values
    assert values["infrastructure.security_headers"].value == [
        "content-security-policy",
        "strict-transport-security",
    ]


@pytest.mark.asyncio
async def test_classifies_authentication_challenge() -> None:
    values = await ResponseProbe().collect(_context(401, {"www-authenticate": "Basic"}))

    assert values["human.http_access_disposition"].value == "authentication_required"
    assert values["human.authentication_challenge"].value is True
    assert values["human.login_required"].value is True
    assert values["human.rate_limited"].value is False
    assert values["human.rate_limited"].confidence == Confidence.CONFIRMED


@pytest.mark.asyncio
async def test_451_is_a_conservative_geographic_restriction_hint() -> None:
    values = await ResponseProbe().collect(_context(451, {}))

    assert values["human.http_access_disposition"].value == ("unavailable_for_legal_reasons")
    assert values["human.geographic_restriction"].value == {
        "detected": True,
        "status": 451,
    }
    assert values["human.geographic_restriction"].confidence == Confidence.POSSIBLE


@pytest.mark.asyncio
async def test_reports_only_specific_waf_response_hints() -> None:
    values = await ResponseProbe().collect(
        _context(
            403,
            {
                "cf-mitigated": "challenge",
                "x-iinfo": "test",
                "x-sucuri-block": "DENY",
                "x-sucuri-id": "test",
                "x-wa-info": "test",
            },
        )
    )

    finding = values["infrastructure.waf"]
    assert finding.value == []
    assert finding.confidence == Confidence.NO_EVIDENCE
    assert values["infrastructure.cdn_hints"].value == []
    assert values["infrastructure.edge_response_hints"].value == [
        "cloudflare",
        "f5",
        "imperva",
        "sucuri",
    ]
    assert values["infrastructure.acceleration_hints"].value == ["f5_big_ip"]
    assert values["infrastructure.challenge_response"].value == {
        "provider": "cloudflare",
        "type": "challenge",
    }


@pytest.mark.asyncio
async def test_collects_response_capabilities_without_cookie_values() -> None:
    values = await ResponseProbe().collect(
        _context(
            200,
            {
                "alt-svc": 'h3=":443"; ma=86400',
                "cf-cache-status": "hit",
                "cf-ray": "abc123-SFO",
                "content-encoding": "br",
            },
            cookie_names=("__cf_bm", "BIGipServerPool", "ordinary_session"),
        )
    )

    assert values["infrastructure.cache_status"].value == [
        {"provider": "cloudflare", "status": "HIT"}
    ]
    assert values["infrastructure.edge_location_hints"].value == {"cloudflare": "SFO"}
    assert values["infrastructure.http3_advertised"].value is True
    assert values["infrastructure.content_encoding"].value == "br"
    assert values["infrastructure.response_cookie_fingerprints"].value == [
        "cloudflare:__cf_bm",
        "f5:BIGipServer*",
    ]
    assert values["infrastructure.bot_management_hints"].value == ["cloudflare"]
    assert values["infrastructure.load_balancer_hints"].value == ["f5"]


@pytest.mark.asyncio
async def test_multiple_challenge_markers_do_not_choose_one_provider() -> None:
    values = await ResponseProbe().collect(
        _context(405, {"cf-mitigated": "challenge", "x-amzn-waf-action": "captcha"})
    )
    challenge = values["infrastructure.challenge_response"]
    assert challenge.value is None and challenge.outcome == ObservationOutcome.ERROR
    assert challenge.evidence[0].http_status == 405
    assert values["infrastructure.waf"].value == ["aws_waf"]
    assert values["infrastructure.edge_response_hints"].value == ["aws_waf", "cloudflare"]


@pytest.mark.asyncio
async def test_failed_fetch_does_not_emit_negative_response_findings() -> None:
    values = await ResponseProbe().collect(
        _context(None, {}, error="URLSafetyError: redirect was rejected")
    )

    assert all(value.value is None for value in values.values())
    assert all(value.confidence == Confidence.UNKNOWN for value in values.values())
    assert all(value.outcome == ObservationOutcome.ERROR for value in values.values())


@pytest.mark.asyncio
@pytest.mark.parametrize("next_result", ["success", "disconnect", "redirect-at-budget"])
async def test_retry_preserves_429_measurement_evidence(next_result: str) -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if calls == 1:
            return httpx.Response(429, headers={"retry-after": "0"})
        if next_result == "disconnect":
            raise httpx.ReadError("connection closed", request=request)
        if next_result == "redirect-at-budget":
            return httpx.Response(302, headers={"Location": "/never-fetched"})
        return httpx.Response(200)

    config = ScanConfig(request_delay_seconds=0, request_budget=2, transient_retry_limit=1)
    async with SiteClient(config, transport=httpx.MockTransport(handler)) as client:
        result = await client.get("https://example.org/")
        context = ProbeContext(
            domain="example.org",
            origin="https://example.org",
            config=config,
            client=client,
            shared={"homepage_response": result},
        )
        values = await ResponseProbe().collect(context)

    rate_limited = values["human.rate_limited"]
    assert calls == 2
    final_status = {"success": 200, "disconnect": None, "redirect-at-budget": 302}[next_result]
    assert [record.status_code for record in result.attempts] == [429, final_status]
    assert (result.error is None) == (next_result == "success")
    assert rate_limited.value is True
    assert [item.http_status for item in rate_limited.evidence] == [429]


@pytest.mark.asyncio
async def test_generic_cache_header_cannot_be_attributed_to_outer_cdn() -> None:
    values = await ResponseProbe().collect(
        _context(
            200,
            {
                "cf-ray": "abc-SFO",
                "x-cache": "HIT from origin-cache",
            },
        )
    )
    assert values["infrastructure.cache_status"].value == [
        {"provider": "unspecified", "status": "HIT from origin-cache"}
    ]


@pytest.mark.asyncio
async def test_security_session_cookies_do_not_prove_bot_management() -> None:
    values = await ResponseProbe().collect(
        _context(
            200,
            {},
            cookie_names=("TS012abc", "incap_ses_123", "__cf_bm"),
        )
    )
    assert values["infrastructure.bot_management_hints"].value == ["cloudflare"]


@pytest.mark.parametrize(
    "header,expected",
    [
        ('h3=":443"; ma=86400', True),
        ('h2=":443", h3-29="alt.example:8443"', True),
        ('H3=":443"', False),
        ("h3=", False),
        ("h3=not-quoted", False),
        ('h3="missing-port"', False),
        ('other="host,h3=:443"', False),
        ('h2=":443"; note="x,h3=bogus"', False),
        ('clear, h3=":443"', False),
        ("clear", False),
        ("", False),
    ],
)
async def test_http3_is_a_case_sensitive_alternative_not_a_substring(
    header: str, expected: bool
) -> None:
    values = await ResponseProbe().collect(_context(200, {"alt-svc": header}))
    finding = values["infrastructure.http3_advertised"]
    assert finding.value is (True if expected else None)
    assert finding.outcome.value == ("observed" if expected else "no_evidence")


@pytest.mark.parametrize(
    "header,expected",
    [
        ("abc-SJC", {"cloudflare": "SJC"}),
        ("abc-lhr", {"cloudflare": "LHR"}),
        ("-SJC", {}),
        ("abc-123", {}),
        ("abc-SJ", {}),
        ("abc-SJCC", {}),
        ("abc", {}),
    ],
)
async def test_edge_location_suffix_scope(header: str, expected: dict[str, str]) -> None:
    values = await ResponseProbe().collect(_context(200, {"cf-ray": header}))
    assert values["infrastructure.edge_location_hints"].value == expected


@pytest.mark.parametrize(
    "name",
    [
        "content-security-policy",
        "permissions-policy",
        "referrer-policy",
        "strict-transport-security",
        "x-content-type-options",
        "x-frame-options",
    ],
)
async def test_each_security_header_presence_is_distinct_from_valid_configuration(
    name: str,
) -> None:
    values = await ResponseProbe().collect(_context(200, {name: ""}))
    assert values["infrastructure.security_headers"].value == [name]
    absent = await ResponseProbe().collect(_context(200, {name + "-report-only": "anything"}))
    assert absent["infrastructure.security_headers"].value == []


async def test_header_values_remain_bounded_and_unknown_cache_statuses_are_preserved() -> None:
    values = await ResponseProbe().collect(
        _context(
            403,
            {
                "server": "x" * 5000,
                "content-encoding": "gzip, custom",
                "cf-cache-status": "new-status",
                "x-cache": "MISS, HIT",
                "cache-control": "no-store",
            },
        )
    )
    assert len(values["infrastructure.server_header"].value) == 2048
    assert values["infrastructure.content_encoding"].value == "gzip, custom"
    assert values["infrastructure.cache_status"].value == [
        {"provider": "cloudflare", "status": "NEW-STATUS"},
        {"provider": "unspecified", "status": "MISS, HIT"},
    ]
    assert values["infrastructure.cache_headers"].value["cache-control"] == "no-store"
