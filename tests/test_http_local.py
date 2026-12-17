"""Real HTTP bytes through the scanner and exports; loopback only, no HTTP mocks."""

import csv
import gzip
import json
import os
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

import httpx
import pytest

from web_openness.analysis import export_analysis
from web_openness.bots import AI_AGENTS
from web_openness.config import ScanConfig
from web_openness.pipeline import Scanner
from web_openness.probes import (
    HomepageProbe,
    MetadataProbe,
    ResponseProbe,
    RobotsProbe,
    SitemapProbe,
)
from web_openness.safety import URLSafetyError
from web_openness.schema import load_domain_snapshot_json
from web_openness.storage import write_snapshot

pytestmark = pytest.mark.skipif(os.getenv("WOI_HTTP_TESTS") != "1", reason="opt-in loopback HTTP")
Reply = tuple[int, dict[str, str], bytes]


@pytest.fixture
def site(monkeypatch: pytest.MonkeyPatch) -> Iterator[tuple[str, dict[str, Reply], list[str]]]:
    replies: dict[str, Reply] = {"/robots.txt": (404, {}, b"")}
    requests: list[str] = []

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def do_GET(self) -> None:
            requests.append(self.path)
            status, headers, body = replies.get(self.path, (500, {}, b"unexpected request"))
            if status == 0:
                self.close_connection = True
                return
            self.send_response(status)
            for key, value in headers.items():
                self.send_header(key, value)
            if "Content-Length" not in headers:
                self.send_header("Content-Length", str(len(body)))
            self.send_header("Connection", "close")
            self.end_headers()
            self.wfile.write(body)
            self.close_connection = True

        def log_message(self, _format: str, *args: object) -> None:
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    origin = f"http://127.0.0.1:{server.server_port}"

    async def only_this_fixture(url: str | httpx.URL, **_kwargs: object) -> tuple[str, ...]:
        parsed = urlsplit(str(url))
        if parsed.scheme != "http" or parsed.netloc != urlsplit(origin).netloc:
            raise URLSafetyError("test attempted to leave the loopback fixture")
        return ("127.0.0.1",)

    # Test-only, exact-origin exception. Production destination checks stay unchanged.
    monkeypatch.setattr("web_openness.pipeline.validate_public_url", only_this_fixture)
    monkeypatch.setattr("web_openness.client.validate_public_url", only_this_fixture)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield origin, replies, requests
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def scanner(*, max_redirects: int = 5, max_response_bytes: int = 500_000) -> Scanner:
    return Scanner(
        ScanConfig(
            page_mode=True,
            request_delay_seconds=0,
            politeness_db_path=None,
            transient_retry_limit=0,
            max_redirects=max_redirects,
            max_response_bytes=max_response_bytes,
        ),
        probes=(RobotsProbe(), HomepageProbe(), MetadataProbe(), ResponseProbe()),
    )


@pytest.mark.parametrize("status", [200, 402])
async def test_usage_and_price_headers_are_evidence_not_access_decisions(
    site: tuple[str, dict[str, Reply], list[str]], status: int
) -> None:
    origin, replies, requests = site
    replies["/page"] = (
        status,
        {
            "Content-Usage": "train-ai=n",
            "TDM-Reservation": "1",
            "Crawler-Price": "0.01",
            "Payment-Required": "opaque-challenge",
            "Set-Cookie": "account=private",
        },
        b"",
    )
    obs = (await scanner().scan(origin + "/page")).observations
    assert requests == ["/robots.txt", "/page"]
    headers = obs["infrastructure.response_headers"].value
    assert headers["content-usage"] == "train-ai=n"
    assert headers["tdm-reservation"] == "1"
    assert headers["crawler-price"] == "0.01"
    assert "payment-required" not in headers and "set-cookie" not in headers
    assert obs["crawler.content_signals"].value == {}
    assert obs["human.http_access_disposition"].value == (
        "reachable" if status == 200 else "payment_required"
    )


@pytest.mark.asyncio
async def test_directives_keep_header_lines_and_html_audiences_separate(
    site: tuple[str, dict[str, Reply], list[str]],
) -> None:
    origin, replies, requests = site
    # Different capitalization keeps two independent field lines in the fixture dict.
    replies["/article"] = (
        200,
        {
            "Content-Type": "text/html",
            "X-Robots-Tag": (
                "googlebot: noindex, unavailable_after: Wed, 03 Dec 2031 12:00:00 GMT, nofollow"
            ),
            "x-robots-tag": "nosnippet, max-image-preview: none",
        },
        b'<meta name="robots" content="index, follow">'
        b'<meta name="robots" content="noai, noimageai">'
        b'<meta name="bingbot" content="a discussion of noindex, nosnippet">',
    )
    result = await scanner().scan(origin + "/article")
    assert requests == ["/robots.txt", "/article"]
    assert result.observations["crawler.page_directives"].value == {
        "header": {
            "googlebot": ["nofollow", "noindex"],
            "robots": ["max-image-preview:none", "nosnippet"],
        },
        "meta": {"robots": ["follow", "index", "noai", "noimageai"], "bingbot": ["nosnippet"]},
    }


@pytest.mark.asyncio
async def test_four_html_declarations_survive_transport_but_never_fetch_the_target(
    site: tuple[str, dict[str, Reply], list[str]],
) -> None:
    origin, replies, requests = site
    body = b"""<base href="/tools/"><meta name="GENERATOR" content=" Small   Press ">
        <script type="Application/LD+JSON; profile=foo">broken JSON</script>
        <link rel="MANIFEST" href="app.webmanifest">
        <link rel="search" href="human-search">
        <link rel="SEARCH" type="Application/OpenSearchDescription+XML; charset=UTF-8"
              href="find.xml">"""
    replies["/page"] = (
        200,
        {"Content-Type": "text/html", "Content-Encoding": "gzip"},
        gzip.compress(body),
    )
    values = (await scanner().scan(origin + "/page")).observations
    assert values["metadata.generator"].value == "Small Press"
    assert values["metadata.json_ld"].value is True
    assert values["metadata.json_ld_types"].outcome.value == "error"
    assert values["metadata.web_manifest_url"].value == origin + "/tools/app.webmanifest"
    assert values["metadata.opensearch_url"].value == origin + "/tools/find.xml"
    assert requests == ["/robots.txt", "/page"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "status,mime,rules,expected_values,visit",
    [
        (200, "text/plain", "# <html> in a comment\n", (True, [], {}, True), True),
        (200, "text/plain", "", (True, [], {}, True), True),
        (
            200,
            "text/plain",
            "\ufeffUSER-AGENT: GPTBot # named\nUser-agent: GPTBOT\n"
            "Disallow: /\nCrawl-delay: 0.123456789\nUser-agent: *\nDisallow: /\nAllow: /$",
            (True, ["gptbot"], {"gptbot": "0.123456789"}, True),
            False,  # Only the exact root is allowed, not the chosen subpage.
        ),
        (
            200,
            "text/plain",
            "User-agent: GPTBot-copy\nCrawl-delay: 0\nUser-agent: *\nDisallow: /",
            (True, [], {"gptbot-copy": "0"}, False),
            False,
        ),
        (200, "text/plain", "Sitemap: https://example.org/map.xml", (True, [], {}, True), True),
        (200, "text/plain", "Not found", (None,) * 4, False),
        (200, "text/html", "User-agent: *\nAllow: /", (None,) * 4, False),
        (200, "text/plain", "<div>Example:\nUser-agent: *\n</div>", (None,) * 4, False),
        (200, "application/json", "{}", (None,) * 4, False),
        (410, "text/html", "Gone", (False, [], {}, True), True),
        (429, "text/plain", "Slow down", (None,) * 4, False),
    ],
)
async def test_robots_declarations_over_http(
    site: tuple[str, dict[str, Reply], list[str]],
    status: int,
    mime: str,
    rules: str,
    expected_values: tuple[object, ...],
    visit: bool,
) -> None:
    origin, replies, requests = site
    replies["/robots.txt"] = status, {"Content-Type": mime}, rules.encode()
    replies["/subpage"] = 200, {}, b""
    values = (await scanner().scan(origin + "/subpage")).observations
    keys = ("robots_exists", "ai_specific_user_agents", "crawl_delays", "homepage_policy_allowed")
    for key, expected in zip(keys, expected_values, strict=True):
        field = values[f"crawler.{key}"]
        assert field.value == expected
        assert field.outcome.value == ("no_evidence" if expected is None else "observed")
        assert field.evidence[0].source_url == origin + "/robots.txt"
    assert requests == (["/robots.txt", "/subpage"] if visit else ["/robots.txt"])


@pytest.mark.asyncio
@pytest.mark.parametrize("delay", ["-1", "NaN", "inf", "1e300"])
async def test_unschedulable_delay_never_authorizes_a_followup(
    site: tuple[str, dict[str, Reply], list[str]], delay: str
) -> None:
    origin, replies, requests = site
    replies["/robots.txt"] = 200, {}, f"User-agent: *\nCrawl-delay: {delay}".encode()
    values = (await scanner().scan(origin + "/page")).observations
    assert values["crawler.homepage_policy_allowed"].value is True  # rule, not a visit
    assert values["crawler.crawl_delays"].value == ({"*": "1e+300"} if delay == "1e300" else {})
    assert values["human.homepage_status"].outcome.value == "skipped"
    assert requests == ["/robots.txt"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "filename,action,status,date_key",
    [
        ("operator-headers-2026-11-29.json", "challenge", 202, "response_date"),
        ("operator-headers-aws-captcha.json", "captcha", 405, "publication_date"),
    ],
)
async def test_operator_published_waf_response(
    site: tuple[str, dict[str, Reply], list[str]],
    filename: str,
    action: str,
    status: int,
    date_key: str,
) -> None:
    sample = json.loads((Path(__file__).resolve().parents[1] / "validation" / filename).read_text())
    # The public fixture is an allowlist, not a redacted HAR.
    assert set(sample) == {
        "source",
        "source_kind",
        date_key,
        "label",
        "label_basis",
        "status",
        "headers",
    }
    assert sample["status"] == status
    assert sample["label"] == {"provider": "aws_waf", "type": action}
    assert sample["headers"] == {"x-amzn-waf-action": action}
    origin, replies, requests = site
    replies["/page"] = sample["status"], sample["headers"], b""
    values = (await scanner().scan(origin + "/page")).observations
    for key, expected in [("challenge_response", sample["label"]), ("waf", ["aws_waf"])]:
        field = values[f"infrastructure.{key}"]
        assert field.value == expected
        assert [item.source_url for item in field.evidence] == [origin + "/page"]
    assert requests == ["/robots.txt", "/page"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "status,action,expected",
    [
        (202, "challenge", "challenge"),
        (405, "captcha", "captcha"),
        (403, "challenge", None),
        (202, "captcha", None),
    ],
)
async def test_waf_action_needs_its_documented_response_pair(
    site: tuple[str, dict[str, Reply], list[str]],
    status: int,
    action: str,
    expected: str | None,
) -> None:
    origin, replies, requests = site
    replies["/page"] = status, {"X-Amzn-Waf-Action": action}, b""
    values = (await scanner().scan(origin + "/page")).observations
    finding = values["infrastructure.challenge_response"]
    assert finding.value == ({"provider": "aws_waf", "type": expected} if expected else None)
    if expected:
        assert [e.source_url for e in finding.evidence] == [origin + "/page"]
    assert requests == ["/robots.txt", "/page"]


@pytest.mark.asyncio
@pytest.mark.parametrize("robots_status", [200, 403])
async def test_provider_and_default_policy_from_real_http_without_extra_requests(
    site: tuple[str, dict[str, Reply], list[str]],
    robots_status: int,
) -> None:
    origin, replies, requests = site
    replies["/robots.txt"] = (
        robots_status,
        {"Set-Cookie": "_pxhd=PRIVATE_VALUE; Path=/"},
        b"User-agent: *\nDisallow: /hidden\nUser-agent: GPTBot\nAllow: /",
    )
    replies["/page"] = (
        200,
        {
            "CF-Ray": "abcd-SJC",
            "Cache-Control": "no-store",
            "CF-Cache-Status": "DYNAMIC",
            "Alt-Svc": 'h3=":443"',
            "Content-Encoding": "gzip",
            "X-Frame-Options": "DENY",
        },
        gzip.compress(b"<html>"),
    )
    snapshot = await scanner().scan(origin + "/page")
    assert snapshot.observations["infrastructure.bot_management_hints"].value == ["human"]
    assert "PRIVATE_VALUE" not in snapshot.model_dump_json()
    if robots_status == 403:
        assert requests == ["/robots.txt"]
        assert snapshot.observations["infrastructure.http3_advertised"].outcome.value == "skipped"
        assert snapshot.observations["crawler.declared_path_policies"].value is None
    else:
        assert requests == ["/robots.txt", "/page"]
        assert snapshot.observations["crawler.declared_path_policies"].value["unmatched"] == {
            "allowed": True,
            "basis": "wildcard",
        }
        expected = {
            "http3_advertised": True,
            "content_encoding": "gzip",
            "edge_location_hints": {"cloudflare": "SJC"},
            "security_headers": ["x-frame-options"],
            "cache_headers": {"cache-control": "no-store", "cf-cache-status": "DYNAMIC"},
            "cache_status": [{"provider": "cloudflare", "status": "DYNAMIC"}],
        }
        for key, value in expected.items():
            assert snapshot.observations[f"infrastructure.{key}"].value == value
        assert snapshot.observations["infrastructure.server_header"].value.startswith("BaseHTTP/")


@pytest.mark.asyncio
async def test_headers_survive_body_limit_but_not_a_transport_failure(
    site: tuple[str, dict[str, Reply], list[str]],
) -> None:
    origin, replies, _ = site
    replies["/page"] = 200, {"CF-Cache-Status": "HIT"}, b"x" * 1000
    snapshot = await scanner(max_response_bytes=100).scan(origin + "/page")
    assert snapshot.observations["infrastructure.cache_status"].value == [
        {"provider": "cloudflare", "status": "HIT"}
    ]
    replies["/page"] = 0, {}, b""
    failed = await scanner().scan(origin + "/page")
    assert failed.observations["infrastructure.cache_status"].outcome.value == "error"
    for key in ["human.http_access_disposition", "human.authentication_challenge"]:
        assert (
            failed.observations[key].value is None
            and failed.observations[key].outcome.value == "error"
        )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "status,disposition",
    [
        (200, "reachable"),
        (204, "reachable"),
        (301, "reachable"),
        (304, "reachable"),
        (401, "authentication_required"),
        (402, "payment_required"),
        (403, "forbidden"),
        (404, "other_client_error"),
        (410, "other_client_error"),
        (429, "rate_limited"),
        (451, "unavailable_for_legal_reasons"),
        (500, "server_error"),
        (503, "server_error"),
        (600, "other_status"),
    ],
)
async def test_status_and_missing_or_present_content_type(
    site: tuple[str, dict[str, Reply], list[str]], status: int, disposition: str
) -> None:
    origin, replies, requests = site
    headers = {"Content-Type": "text/plain; charset=utf-8"} if status != 204 else {}
    replies["/page"] = status, headers, b""
    snapshot = await scanner().scan(origin + "/page")
    assert snapshot.observations["human.http_access_disposition"].value == disposition
    assert snapshot.observations["human.homepage_status"].value == status
    assert snapshot.observations["human.homepage_status"].outcome.value == "observed"
    media_type = snapshot.observations["human.homepage_content_type"]
    assert (media_type.value, media_type.outcome.value) == (
        headers.get("Content-Type"),
        "no_evidence" if status == 204 else "observed",
    )
    assert snapshot.observations["metadata.feeds"].outcome.value == "skipped"
    assert requests == ["/robots.txt", "/page"]  # Includes no retries for 429/503.


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "header,expected",
    [
        ("", False),
        (" , ", False),
        ('realm="not a scheme"', False),
        ('Basic realm="one,two", Bearer', True),
        ("New-Scheme", True),
    ],
)
async def test_authentication_is_final_response_evidence(
    site: tuple[str, dict[str, Reply], list[str]], header: str, expected: bool
) -> None:
    origin, replies, requests = site
    replies["/start"] = 302, {"Location": "/end", "WWW-Authenticate": "Basic"}, b""
    replies["/end"] = 200, {"WWW-Authenticate": header}, b""
    values = (await scanner().scan(origin + "/start")).observations
    for key, answer in [
        ("authentication_challenge", expected),
        ("http_access_disposition", "reachable"),
    ]:
        field = values[f"human.{key}"]
        assert field.value == answer
        assert [item.source_url for item in field.evidence] == [origin + "/end"]
    assert values["human.login_required"].value is None  # A 200 may advertise optional auth.
    assert requests == ["/robots.txt", "/start", "/end"]


@pytest.mark.asyncio
async def test_ai_policy_map_is_for_the_root_not_the_selected_path(
    site: tuple[str, dict[str, Reply], list[str]],
) -> None:
    origin, replies, requests = site
    replies["/robots.txt"] = (
        200,
        {},
        (
            b"User-agent: *\nDisallow: /\nAllow: /article\n"
            b"User-agent: gPTbOt\nAllow: /$\nDisallow: /article"
        ),
    )
    replies["/article"] = 200, {}, b""
    values = (await scanner().scan(origin + "/article")).observations
    assert values["crawler.ai_homepage_policies"].value == {
        bot: bot == "gptbot" for bot in AI_AGENTS
    }
    assert values["crawler.declared_path_policies"].value["tokens"] == {"*": True, "gptbot": False}
    assert requests == ["/robots.txt", "/article"]  # One scanner identity, not one visit per bot.


@pytest.mark.asyncio
@pytest.mark.parametrize("final_status,broken_body", [(403, False), (429, True), (0, False)])
async def test_received_statuses_include_redirects_but_not_missing_responses(
    site: tuple[str, dict[str, Reply], list[str]], final_status: int, broken_body: bool
) -> None:
    origin, replies, requests = site
    replies["/start"] = 302, {"Location": "/end"}, b""
    replies["/end"] = final_status, {"Content-Length": "500"} if broken_body else {}, b""
    values = (await scanner().scan(origin + "/start")).observations
    assert requests == ["/robots.txt", "/start", "/end"]
    counts = {"404": 1, "302": 1}
    if final_status:
        counts[str(final_status)] = 1
    assert values["crawler.http_status_distribution"].value == counts
    total = sum(counts.values())
    for status in (403, 429):
        n = int(final_status == status)
        assert values[f"crawler.http_{status}_frequency"].value == {
            "count": n,
            "response_count": total,
            "rate": n / total,
        }
    limited = values["human.rate_limited"]
    if final_status == 0:
        assert limited.value is None and limited.outcome.value == "error"
    else:
        assert limited.value is (final_status == 429)
    if final_status == 429:
        assert [e.http_status for e in limited.evidence] == [429]
        assert values["human.homepage_status"].outcome.value == "error"


@pytest.mark.asyncio
@pytest.mark.parametrize("status", [403, 429, 0])
async def test_failed_or_blocked_robots_is_not_a_page_level_limit(
    site: tuple[str, dict[str, Reply], list[str]],
    status: int,
) -> None:
    origin, replies, requests = site
    replies["/robots.txt"] = status, {}, b""
    values = (await scanner().scan(origin + "/")).observations
    assert requests == ["/robots.txt"]
    assert values["human.rate_limited"].outcome.value == "skipped"
    assert values["crawler.http_status_distribution"].value == (
        {str(status): 1} if status else None
    )
    for code in (403, 429):
        rate = values[f"crawler.http_{code}_frequency"]
        assert (rate.value["rate"] if rate.value is not None else None) == (
            float(code == status) if status else None
        )


@pytest.mark.asyncio
async def test_redirect_gzip_charset_snapshot_and_export(
    site: tuple[str, dict[str, Reply], list[str]], tmp_path: Path
) -> None:
    origin, replies, requests = site
    replies["/start"] = 302, {"Location": "/article/page"}, b""
    body = (
        '<html lang="fr"><base href="../assets/"><link rel="canonical" href="café">'
        '<link rel="alternate" type="application/feed+json" href="feed.json">'
        '<meta name="og:title" content="Café">'
    ).encode("latin-1")
    replies["/article/page"] = (
        200,
        {"Content-Type": "text/html; charset=iso-8859-1", "Content-Encoding": "gzip"},
        gzip.compress(body),
    )
    snapshot = await scanner().scan(origin + "/start")
    expected = {
        "human.homepage_status": 200,
        "human.homepage_content_type": "text/html; charset=iso-8859-1",
        "metadata.feeds": [origin + "/assets/feed.json"],
        "metadata.canonical_url": origin + "/assets/café",
        "metadata.html_language": "fr",
        "metadata.open_graph": True,
    }
    assert {key: snapshot.observations[key].value for key in expected} == expected
    assert requests == ["/robots.txt", "/start", "/article/page"]
    assert snapshot.request_count == 3
    path = write_snapshot(snapshot, tmp_path / "snapshots")
    loaded = load_domain_snapshot_json(path.read_text())
    assert loaded.model_dump() == snapshot.model_dump()
    output = export_analysis(tmp_path / "snapshots", tmp_path / "export")
    with output.observations_path.open() as handle:
        rows = {row["signal"]: row for row in csv.DictReader(handle)}
    assert {key: json.loads(rows[key]["value_json"]) for key in expected} == expected


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "scenario",
    [
        "robots-denied",
        "path-redirect-denied",
        "other-origin",
        "redirect-loop",
        "partial-body",
        "no-response",
        "body-limit",
    ],
)
async def test_incomplete_collection_never_becomes_negative_metadata(
    site: tuple[str, dict[str, Reply], list[str]], scenario: str
) -> None:
    origin, replies, requests = site
    options: dict[str, int] = {}
    replies["/page"] = 200, {"Content-Type": "text/html"}, b"<html>" + b" " * 300
    if scenario in {"robots-denied", "path-redirect-denied"}:
        path = "/page" if scenario == "robots-denied" else "/private"
        replies["/robots.txt"] = 200, {}, f"User-agent: *\nDisallow: {path}\n".encode()
        if scenario == "path-redirect-denied":
            replies["/page"] = 302, {"Location": "/private"}, b""
    elif scenario == "other-origin":
        replies["/page"] = 302, {"Location": "https://must-not-contact.invalid/"}, b""
    elif scenario == "redirect-loop":
        replies["/page"] = 302, {"Location": "/page"}, b""
        options["max_redirects"] = 1
    elif scenario == "partial-body":
        replies["/page"] = 200, {"Content-Type": "text/html", "Content-Length": "999"}, b"<html>"
    elif scenario == "no-response":
        replies["/page"] = 0, {}, b""
    else:
        options["max_response_bytes"] = 100
    snapshot = await scanner(**options).scan(origin + "/page")
    for key in ("feeds", "canonical_url", "html_language", "open_graph"):
        actual = snapshot.observations[f"metadata.{key}"]
        assert (actual.value, actual.outcome.value) == (
            None,
            "skipped" if scenario == "robots-denied" else "error",
        )
    status = snapshot.observations["human.homepage_status"]
    content_type = snapshot.observations["human.homepage_content_type"]
    if scenario == "body-limit":
        assert (status.value, content_type.value) == (200, "text/html")
    else:
        assert status.value is content_type.value is None
        assert (
            status.outcome.value
            == content_type.outcome.value
            == ("skipped" if scenario == "robots-denied" else "error")
        )
    if scenario == "robots-denied":
        assert requests == ["/robots.txt"]
    elif scenario == "redirect-loop":
        assert requests == ["/robots.txt", "/page", "/page"]
    else:
        assert requests == ["/robots.txt", "/page"]


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["urlset", "sitemapindex", "truncated", "forbidden"])
async def test_real_sitemap_fetch_and_policy(
    site: tuple[str, dict[str, Reply], list[str]], kind: str, tmp_path: Path
) -> None:
    origin, replies, requests = site
    replies["/robots.txt"] = (
        200,
        {"Content-Type": "text/plain"},
        (f"\ufeffUser-agent: *\nDisallow: /private\nSitemap: {origin}/map.xml\n").encode(),
    )
    root = "sitemapindex" if kind == "sitemapindex" else "urlset"
    child = "sitemap" if root == "sitemapindex" else "url"
    body = f'<{root} xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"><{child}><loc>{origin}/private</loc></{child}></{root}>'.encode()
    if kind == "truncated":
        body += b" " * 1000
    replies["/map.xml"] = (
        (403 if kind == "forbidden" else 200),
        {"Content-Type": "application/xml", "Content-Encoding": "gzip"},
        gzip.compress(body),
    )
    snapshot = await Scanner(
        ScanConfig(
            request_delay_seconds=0,
            politeness_db_path=None,
            transient_retry_limit=0,
            max_response_bytes=300 if kind == "truncated" else 10000,
        ),
        probes=(RobotsProbe(), SitemapProbe()),
    ).scan(origin)
    assert requests == ["/robots.txt", "/map.xml"]  # Never fetch the entry or any child map.
    assert snapshot.observations["crawler.user_agents"].value == ["*"]
    exists = snapshot.observations["metadata.sitemap_exists"]
    assert (exists.value, exists.outcome.value) == (
        (None, "error") if kind in {"forbidden", "truncated"} else (True, "observed")
    )
    if kind in {"urlset", "sitemapindex"}:
        assert snapshot.observations["metadata.sitemap_document_type"].value == kind
        assert snapshot.observations["metadata.sitemap_url_count"].value == (
            1 if kind == "urlset" else 0
        )
        assert snapshot.observations["metadata.sitemap_child_sitemap_count"].value == (
            1 if kind == "sitemapindex" else 0
        )
    path = write_snapshot(snapshot, tmp_path / "snapshots")
    assert load_domain_snapshot_json(path.read_text()).model_dump() == snapshot.model_dump()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "status,body,limit,outcome,tokens",
    [
        (200, b"User-agent: *\nAllow: /", 1000, "observed", ["*"]),
        (404, b"Missing", 1000, "observed", []),
        (410, b"Gone", 1000, "observed", []),
        (403, b"Forbidden", 1000, "no_evidence", None),
        (429, b"Slow down", 1000, "no_evidence", None),
        (500, b"Error", 1000, "no_evidence", None),
        (200, b"<html>Fallback</html>", 1000, "no_evidence", None),
        (200, b"User-agent: *\n" + b" " * 200, 100, "error", None),
        (0, b"", 1000, "error", None),
    ],
)
async def test_real_robots_status_and_unavailable_declarations(
    site: tuple[str, dict[str, Reply], list[str]],
    status: int,
    body: bytes,
    limit: int,
    outcome: str,
    tokens: list[str] | None,
) -> None:
    origin, replies, requests = site
    replies["/robots.txt"] = status, {"Content-Type": "text/plain"}, body
    snapshot = await Scanner(
        ScanConfig(
            request_delay_seconds=0,
            politeness_db_path=None,
            transient_retry_limit=0,
            max_response_bytes=limit,
        ),
        probes=(RobotsProbe(),),
    ).scan(origin)
    actual_status = snapshot.observations["crawler.robots_status"]
    assert (actual_status.value, actual_status.outcome.value) == (
        (status, "observed") if status else (None, "error")
    )
    names = snapshot.observations["crawler.user_agents"]
    assert (names.value, names.outcome.value) == (tokens, outcome)
    for key in ("crawler.sitemaps", "crawler.declared_path_policies"):
        finding = snapshot.observations[key]
        assert finding.outcome.value == outcome
        if tokens is None:
            assert finding.value is None  # Unknown is not an empty declaration.
    assert requests == ["/robots.txt"]
