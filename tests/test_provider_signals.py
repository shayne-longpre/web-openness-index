"""Documented passive markers through the real scanner/client path; no extra probes."""

import httpx
import pytest

from web_openness.config import ScanConfig
from web_openness.pipeline import Scanner
from web_openness.probes import HomepageProbe, ResponseProbe, RobotsProbe


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "cookie,expected,role",
    [
        ("__cf_bm", "cloudflare:__cf_bm", "cloudflare"),
        ("cf_clearance", "cloudflare:cf_clearance", None),
        ("__cflb", "cloudflare:__cflb", None),
        ("_abck", "akamai:_abck", "akamai"),
        ("ak_bmsc", "akamai:ak_bmsc", None),
        ("bm_sz", "akamai:bm_sz", "akamai"),
        ("bm_sv", "akamai:bm_sv", "akamai"),
        ("datadome", "datadome:datadome", "datadome"),
        ("_pxhd", "human:_pxhd", "human"),
        ("_pxvid", "human:_pxvid", None),
        ("__pxvid", "human:__pxvid", None),
        ("pxcts", "human:pxcts", None),
        ("_px3", "human:_px3", "human"),
        ("aws-waf-token", "aws_waf:aws-waf-token", None),
        ("incap_ses_123_456", "imperva:session_cookie", None),
        ("visid_incap_123", "imperva:session_cookie", None),
        ("BIGipServerPool", "f5:BIGipServer*", None),
        ("TS0113E842", "f5:TS*", None),
        ("TS0113E842028", "f5:TS*", None),
        ("__CF_BM", None, None),
        ("DATADOME", None, None),
        ("TS1", None, None),
        ("bigipserverpool", None, None),
        ("incap_ses_fake", None, None),
        ("_px_not_a_documented_cookie", None, None),
    ],
)
async def test_cookie_marker_taxonomy(cookie: str, expected: str | None, role: str | None) -> None:
    calls = []

    def respond(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        if request.url.path == "/robots.txt":
            return httpx.Response(200, text="User-agent: *\nAllow: /")
        return httpx.Response(200, headers=[("Set-Cookie", f"{cookie}=PRIVATE_VALUE; Path=/")])

    snapshot = await Scanner(
        ScanConfig(request_delay_seconds=0),
        probes=(RobotsProbe(), HomepageProbe(), ResponseProbe()),
        transport=httpx.MockTransport(respond),
    ).scan("example.org")
    assert snapshot.observations["infrastructure.response_cookie_fingerprints"].value == (
        [expected] if expected else []
    )
    assert snapshot.observations["infrastructure.bot_management_hints"].value == (
        [role] if role else []
    )
    assert snapshot.observations["infrastructure.waf"].value == []
    assert snapshot.observations["infrastructure.challenge_response"].value is None
    assert "PRIVATE_VALUE" not in snapshot.model_dump_json()
    assert calls == ["/robots.txt", "/"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "status,headers,provider,kind",
    [
        (403, {"CF-Mitigated": "challenge"}, "cloudflare", "challenge"),
        (200, {"CF-Mitigated": "challenge"}, "cloudflare", "challenge"),
        (403, {"CF-Mitigated": "not-challenge"}, None, None),
        (403, {"CF-Ray": "0123-SJC"}, None, None),
        (202, {"X-Amzn-Waf-Action": "challenge"}, "aws_waf", "challenge"),
        (405, {"X-Amzn-Waf-Action": "captcha"}, "aws_waf", "captcha"),
        (200, {"X-Amzn-Waf-Action": "challenge"}, None, None),
        (405, {}, None, None),
        (202, {}, None, None),
        (200, {}, None, None),
        (402, {"Content-Type": "application/json"}, None, None),
        (403, {"X-Amz-Cf-Id": "cdn-only"}, None, None),
        (403, {"X-Sucuri-Block": "DENY"}, None, None),
        (403, {"Access-Control-Expose-Headers": "x-amzn-waf-action"}, None, None),
        (202, {"X-Amzn-Waf-Action": "captcha"}, None, None),
        (405, {"X-Amzn-Waf-Action": "challenge"}, None, None),
        (200, {"X-Sucuri-ID": "11012"}, None, None),
        (200, {"X-Sucuri-Block": ""}, None, None),
        (403, {"Server": "not-cloudflare-or-akamai"}, None, None),
    ],
)
async def test_challenge_is_not_inferred_from_a_cdn_or_status_alone(
    status: int, headers: dict[str, str], provider: str | None, kind: str | None
) -> None:
    def respond(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            return httpx.Response(404)
        return httpx.Response(status, headers=headers)

    snapshot = await Scanner(
        ScanConfig(request_delay_seconds=0),
        probes=(RobotsProbe(), HomepageProbe(), ResponseProbe()),
        transport=httpx.MockTransport(respond),
    ).scan("example.org")
    assert snapshot.observations["infrastructure.challenge_response"].value == (
        {"provider": provider, "type": kind} if provider else None
    )
    assert snapshot.observations["infrastructure.waf"].value == (
        ["aws_waf"] if provider == "aws_waf" else []
    )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "server,found",
    [("volt-adc", True), ("VOLT-ADC", True), ("not-volt-adc", False), ("Vercel", False)],
)
async def test_f5_header_is_a_routing_clue_not_a_security_product(server: str, found: bool) -> None:
    def respond(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            return httpx.Response(404)
        return httpx.Response(200, headers={"Server": server}, text="F5, Kasada, BotID")

    snapshot = await Scanner(
        ScanConfig(request_delay_seconds=0),
        probes=(RobotsProbe(), HomepageProbe(), ResponseProbe()),
        transport=httpx.MockTransport(respond),
    ).scan("example.org")
    results = snapshot.observations
    assert results["infrastructure.load_balancer_hints"].value == (
        ["f5_distributed_cloud"] if found else []
    )
    assert results["infrastructure.edge_response_hints"].value == (["f5"] if found else [])
    for key in ("cdn", "waf", "bot_management_hints", "acceleration_hints"):
        assert results[f"infrastructure.{key}"].value == []


@pytest.mark.asyncio
@pytest.mark.parametrize("robots_status", [200, 403])
async def test_provider_evidence_survives_robots_stop_or_a_cookie_free_homepage(
    robots_status: int,
) -> None:
    calls = []

    def respond(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        if request.url.path == "/robots.txt":
            return httpx.Response(
                robots_status,
                headers=[("Set-Cookie", "datadome=SECRET"), ("Set-Cookie", "_pxhd=SECRET")],
                text="User-agent: *\nAllow: /",
            )
        return httpx.Response(200)

    snapshot = await Scanner(
        ScanConfig(request_delay_seconds=0),
        probes=(RobotsProbe(), HomepageProbe(), ResponseProbe()),
        transport=httpx.MockTransport(respond),
    ).scan("example.org")
    finding = snapshot.observations["infrastructure.bot_management_hints"]
    assert finding.value == ["datadome", "human"]
    assert [e.source_url for e in finding.evidence] == ["https://example.org/robots.txt"]
    assert calls == (["/robots.txt", "/"] if robots_status == 200 else ["/robots.txt"])
    assert "SECRET" not in snapshot.model_dump_json()
    if robots_status == 403:
        assert snapshot.observations["human.homepage_status"].outcome.value == "skipped"
        assert snapshot.observations["infrastructure.server_header"].value is None


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "rules,allowed,basis,gptbot",
    [
        ("User-agent: *\nDisallow: /", False, "wildcard", False),
        ("User-agent: *\nDisallow: /\nUser-agent: GPTBot\nAllow: /", False, "wildcard", True),
        ("User-agent: GPTBot\nDisallow: /", True, "no_applicable_rule", False),
        ("User-agent: OtherBot\nDisallow: /", True, "no_applicable_rule", True),
        ("User-agent: *\nDisallow:", True, "wildcard", True),
        ("", True, "no_applicable_rule", True),
    ],
)
async def test_named_wildcard_and_unmatched_bot_policies(
    rules: str,
    allowed: bool,
    basis: str,
    gptbot: bool,
) -> None:
    snapshot = await Scanner(
        ScanConfig(request_delay_seconds=0),
        probes=(RobotsProbe(),),
        transport=httpx.MockTransport(lambda request: httpx.Response(200, text=rules)),
    ).scan("example.org")
    assert snapshot.observations["crawler.declared_path_policies"].value["unmatched"] == {
        "allowed": allowed,
        "basis": basis,
    }
    assert snapshot.observations["crawler.ai_homepage_policies"].value["gptbot"] is gptbot
