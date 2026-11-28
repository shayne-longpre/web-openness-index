"""Crawler-policy and sitemap outcome matrices through the normal scanner."""

import httpx
import pytest

from web_openness.config import ScanConfig
from web_openness.pipeline import Scanner
from web_openness.probes import RobotsProbe, SitemapProbe
from web_openness.probes.sitemap import SitemapParseError, parse_sitemap

NS = "http://www.sitemaps.org/schemas/sitemap/0.9"


@pytest.mark.parametrize(
    "body,kind,urls,children",
    [
        (f'<urlset xmlns="{NS}"><url/><url/></urlset>', "urlset", 2, 0),
        (f'<sitemapindex xmlns="{NS}"><sitemap/><sitemap/></sitemapindex>', "sitemapindex", 0, 2),
        ("<urlset/>", "urlset", 0, 0),
        ("<sitemapindex/>", "sitemapindex", 0, 0),
        (f'<s:urlset xmlns:s="{NS}"><s:url/></s:urlset>', "urlset", 1, 0),
        (
            f'<urlset xmlns="{NS}" xmlns:x="urn:extension"><x:url/><url><x:url/></url></urlset>',
            "urlset",
            1,
            0,
        ),
    ],
)
def test_sitemap_shapes(body: str, kind: str, urls: int, children: int) -> None:
    result = parse_sitemap(body.encode())
    assert (result.document_type, result.url_count, result.child_sitemap_count) == (
        kind,
        urls,
        children,
    )


@pytest.mark.parametrize(
    "body",
    [
        b"",
        b"<html>Not a map</html>",
        b"<urlset>",
        b"<URLSET/>",
        b'<urlset xmlns="urn:not-a-sitemap"><url/></urlset>',
        '<!DOCTYPE urlset [<!ENTITY name "expanded">]><urlset>&name;</urlset>'.encode("utf-16"),
        b'<!DOCTYPE urlset SYSTEM "https://must-not-fetch.invalid/evil"><urlset/>',
    ],
)
def test_invalid_sitemap_is_not_a_recognized_map(body: bytes) -> None:
    with pytest.raises(SitemapParseError):
        parse_sitemap(body)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "rules,path,token,allowed",
    [
        ("User-agent: *\nDisallow: /", "/", "*", False),
        ("User-agent: *\nDisallow:", "/", "*", True),
        (
            "User-agent: *\nDisallow: /private\nAllow: /private/public$",
            "/private/public",
            "*",
            True,
        ),
        (
            "User-agent: *\nDisallow: /private\nAllow: /private/public$",
            "/private/public/next",
            "*",
            False,
        ),
        ("User-agent: *\nDisallow: /\nUser-agent: NamedBot\nAllow: /", "/", "namedbot", True),
        (
            "User-agent: NamedBot\nDisallow: /private\n"
            "User-agent: NAMEDBOT\nAllow: /private/public",
            "/private/public",
            "namedbot",
            True,
        ),
        ("User-agent: *\nDisallow: /same\nAllow: /same", "/same", "*", True),
        ("User-agent: *\nDisallow: /Case", "/case", "*", True),
        ("User-agent: *\nDisallow: /*.pdf$", "/paper.pdf", "*", False),
        ("User-agent: *\nDisallow: /*.pdf$", "/paper.pdf?download=1", "*", True),
        ("User-agent: *\nDisallow: /caf%C3%A9", "/café", "*", False),
        ("\ufeffUSER-AGENT: NewBot # note\r\nDisallow: /private", "/private", "newbot", False),
    ],
)
async def test_declared_policy_options(rules: str, path: str, token: str, allowed: bool) -> None:
    calls = []

    def respond(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        assert request.url.path == "/robots.txt"
        return httpx.Response(200, text=rules)

    snapshot = await Scanner(
        ScanConfig(page_mode=True, request_delay_seconds=0),
        probes=(RobotsProbe(),),
        transport=httpx.MockTransport(respond),
    ).scan("https://example.org" + path)
    observed = snapshot.observations["crawler.declared_path_policies"]
    assert observed.value["tokens"][token] is allowed
    assert observed.outcome.value == "observed"
    assert observed.evidence[0].content_sha256
    assert calls == ["/robots.txt"]  # Policy inspection never impersonates the named bot.


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "status,body,expected,outcome",
    [
        (200, "<urlset><url/></urlset>", True, "observed"),
        (404, "Not found", False, "observed"),
        (410, "Gone", False, "observed"),
        (403, "Forbidden", None, "error"),
        (429, "Too many requests", None, "error"),
        (500, "Error", None, "error"),
        (200, "<html>Fallback</html>", None, "error"),
    ],
)
async def test_sitemap_fetch_outcomes(
    status: int, body: str, expected: bool | None, outcome: str
) -> None:
    calls = []

    def respond(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        return (
            httpx.Response(404)
            if request.url.path == "/robots.txt"
            else httpx.Response(status, text=body)
        )

    snapshot = await Scanner(
        ScanConfig(request_delay_seconds=0, transient_retry_limit=0),
        probes=(RobotsProbe(), SitemapProbe()),
        transport=httpx.MockTransport(respond),
    ).scan("example.org")
    actual = snapshot.observations["metadata.sitemap_exists"]
    assert (actual.value, actual.outcome.value) == (expected, outcome)
    assert snapshot.observations["metadata.sitemap_status"].value == status
    assert calls == ["/robots.txt", "/sitemap.xml"]


@pytest.mark.asyncio
async def test_robot_declarations_do_not_disappear_at_bom_or_comments() -> None:
    rules = (
        "\ufeffUser-Agent: NewBot # note\nuser-agent: *\n"
        "Sitemap: https://example.org/map.xml\nSitemap: https://example.org/map.xml\n"
    )
    snapshot = await Scanner(
        ScanConfig(request_delay_seconds=0),
        probes=(RobotsProbe(),),
        transport=httpx.MockTransport(lambda _: httpx.Response(200, text=rules)),
    ).scan("example.org")
    assert snapshot.observations["crawler.user_agents"].value == ["*", "newbot"]
    assert snapshot.observations["crawler.sitemaps"].value == ["https://example.org/map.xml"]
