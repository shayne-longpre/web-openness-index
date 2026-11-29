"""Outcome matrices through Scanner -> HTTP client -> probes, not parser-only calls."""

import httpx
import pytest

from web_openness.config import ScanConfig
from web_openness.pipeline import Scanner
from web_openness.probes import HomepageProbe, MetadataProbe, RobotsProbe

CORE_PROBES = (RobotsProbe(), HomepageProbe(), MetadataProbe())


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "html,signal,expected,outcome",
    [
        pytest.param(
            '<link rel="canonical" href="">',
            "canonical_url",
            "https://example.org/section/page",
            "observed",
            id="empty-canonical-self",
        ),
        pytest.param(
            '<base href=""><base href="/wrong/"><link rel="canonical" href="article">',
            "canonical_url",
            "https://example.org/section/article",
            "observed",
            id="empty-base",
        ),
        pytest.param(
            '<link rel="canonical" href="https://[broken"><link rel="canonical" href="/valid">',
            "canonical_url",
            None,
            "error",
            id="canonical-mixed-validity",
        ),
        pytest.param(
            '<link rel="canonical" href="/same">' * 51,
            "canonical_url",
            None,
            "error",
            id="canonical-cap",
        ),
        pytest.param(
            '<template><meta property="og:ignored"></template><meta name="og:title">',
            "open_graph",
            True,
            "observed",
            id="marker-after-template",
        ),
        pytest.param(
            '<link rel="alternate" type="application/rss+xml" href="https://[broken">',
            "feeds",
            None,
            "error",
            id="invalid-feed-url",
        ),
        pytest.param(
            '<link rel="alternate" type="application/feed+json" href="  ">',
            "feeds",
            None,
            "error",
            id="empty-link-does-not-mean-homepage-feed",
        ),
        pytest.param(
            '<link rel="alternate" type="application/rss+xml" href="/rss">',
            "feeds",
            ["https://example.org/rss"],
            "observed",
            id="rss",
        ),
        pytest.param(
            '<LINK REL="help ALTERNATE" TYPE=" Application/Atom+XML ; charset=utf-8 " HREF="feed">',
            "feeds",
            ["https://example.org/section/feed"],
            "observed",
            id="atom-parameters",
        ),
        pytest.param(
            '<link rel="alternate" type="application/feed+json" href="//feeds.example.org/json">',
            "feeds",
            ["https://feeds.example.org/json"],
            "observed",
            id="json-feed",
        ),
        pytest.param(
            '<link rel="alternate" type="application/json" href="/api">'
            '<a rel="alternate" type="application/rss+xml" href="/rss">RSS</a>'
            '<link rel="notalternate" type="application/rss+xml" href="/wrong">',
            "feeds",
            [],
            "no_evidence",
            id="feed-lookalikes",
        ),
        pytest.param(
            '<link rel="alternate" type="application/rss+xml" href="/rss">' * 2,
            "feeds",
            ["https://example.org/rss"],
            "observed",
            id="feed-deduplication",
        ),
        pytest.param(
            '<base href="/assets/"><base href="/ignored/">'
            '<link rel="alternate" type="application/rss+xml" href="feed">',
            "feeds",
            ["https://example.org/assets/feed"],
            "observed",
            id="first-base",
        ),
        pytest.param(
            '<base href="https://[broken"><base href="/ignored/">'
            '<link rel="canonical" href="article">',
            "canonical_url",
            "https://example.org/section/article",
            "observed",
            id="invalid-base",
        ),
        pytest.param(
            '<link rel="canonical" href="/one">' * 2,
            "canonical_url",
            "https://example.org/one",
            "observed",
            id="canonical-duplicates",
        ),
        pytest.param(
            '<link rel="canonical" href="/one"><link rel="canonical" href="/two">',
            "canonical_url",
            None,
            "error",
            id="canonical-conflict",
        ),
        pytest.param(
            '<link rel="canonical" href="https://host.invalid:bad/a">',
            "canonical_url",
            None,
            "error",
            id="canonical-invalid-port",
        ),
        pytest.param(
            '<link rel="canonical" href="javascript:alert(1)">',
            "canonical_url",
            None,
            "error",
            id="canonical-unsafe-scheme",
        ),
        pytest.param(
            '<html lang="fr-CA"><div lang="en">English text</div>',
            "html_language",
            "fr-CA",
            "observed",
            id="declared-language",
        ),
        pytest.param(
            '<html lang=""><div lang="fr">Texte</div><html lang="en">',
            "html_language",
            None,
            "no_evidence",
            id="empty-root-language",
        ),
        pytest.param(
            '<div lang="fr">Texte</div>',
            "html_language",
            None,
            "no_evidence",
            id="no-root-language",
        ),
        pytest.param(
            '<meta PROPERTY="og:title" content="A">',
            "open_graph",
            True,
            "observed",
            id="og-property",
        ),
        pytest.param(
            '<meta name="OG:title" content="A">', "open_graph", True, "observed", id="og-name"
        ),
        pytest.param(
            '<meta name="description" content="og:title">'
            '<!-- <meta property="og:title"> -->'
            "<script>const example = '<meta property=\"og:title\">';</script>",
            "open_graph",
            False,
            "no_evidence",
            id="og-lookalikes",
        ),
        pytest.param(
            '<template><template><meta property="og:title"></template></template>'
            '<textarea><meta property="og:title"></textarea>'
            '<title><meta property="og:title"></title>',
            "open_graph",
            False,
            "no_evidence",
            id="inert-markup",
        ),
    ],
)
async def test_html_taxonomy(html: str, signal: str, expected: object, outcome: str) -> None:
    requested = []

    def handler(request: httpx.Request) -> httpx.Response:
        requested.append(str(request.url))
        if request.url.path == "/robots.txt":
            return httpx.Response(404)
        assert request.url.path == "/section/page"
        return httpx.Response(200, headers={"content-type": "text/html"}, text=html)

    snapshot = await Scanner(
        ScanConfig(page_mode=True, request_delay_seconds=0),
        probes=CORE_PROBES,
        transport=httpx.MockTransport(handler),
    ).scan("https://example.org/section/page")
    actual = snapshot.observations[f"metadata.{signal}"]
    assert (actual.value, actual.outcome.value) == (expected, outcome)
    assert requested == ["https://example.org/robots.txt", "https://example.org/section/page"]
    assert actual.evidence[0].http_status == 200
    assert actual.evidence[0].content_sha256


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "content_type,expected",
    [
        ("text/html; charset=iso-8859-1", "https://example.org/café"),
        ("application/xhtml+xml; charset=iso-8859-1", "https://example.org/café"),
        ("application/not-text/html", None),
        ("text/html-fake", None),
        ("application/json", None),
    ],
)
async def test_media_type_and_http_charset(content_type: str, expected: str | None) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            return httpx.Response(404)
        return httpx.Response(
            200,
            headers={"content-type": content_type},
            content='<link rel="canonical" href="/café">'.encode("latin-1"),
        )

    snapshot = await Scanner(
        ScanConfig(request_delay_seconds=0),
        probes=CORE_PROBES,
        transport=httpx.MockTransport(handler),
    ).scan("example.org")
    actual = snapshot.observations["metadata.canonical_url"]
    assert actual.value == expected
    assert actual.outcome.value == ("observed" if expected else "skipped")
    assert snapshot.observations["human.homepage_content_type"].value == content_type


@pytest.mark.asyncio
@pytest.mark.parametrize("truncated", [True, False])
async def test_partial_or_overflowing_feed_list_is_not_claimed_complete(truncated: bool) -> None:
    body = '<link rel="alternate" type="application/rss+xml" href="/feed">' + " " * 400
    if not truncated:
        body = "".join(
            f'<link rel="alternate" type="application/rss+xml" href="/{i}">' for i in range(51)
        )

    def handler(request: httpx.Request) -> httpx.Response:
        return (
            httpx.Response(404)
            if request.url.path == "/robots.txt"
            else httpx.Response(200, headers={"content-type": "text/html"}, text=body)
        )

    snapshot = await Scanner(
        ScanConfig(request_delay_seconds=0, max_response_bytes=200 if truncated else 10000),
        probes=CORE_PROBES,
        transport=httpx.MockTransport(handler),
    ).scan("example.org")
    actual = snapshot.observations["metadata.feeds"]
    assert (actual.value, actual.outcome.value) == (None, "error")


@pytest.mark.asyncio
async def test_truncation_keeps_presence_not_an_unambiguous_canonical() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            return httpx.Response(404)
        return httpx.Response(
            200,
            headers={"content-type": "text/html"},
            text='<html lang="en"><meta name="og:title"><link rel="canonical" href="/one">'
            + " " * 500,
        )

    snapshot = await Scanner(
        ScanConfig(request_delay_seconds=0, max_response_bytes=200),
        probes=CORE_PROBES,
        transport=httpx.MockTransport(handler),
    ).scan("example.org")
    assert snapshot.observations["metadata.open_graph"].value is True
    assert snapshot.observations["metadata.html_language"].value == "en"
    canonical = snapshot.observations["metadata.canonical_url"]
    assert (canonical.value, canonical.outcome.value) == (None, "error")
