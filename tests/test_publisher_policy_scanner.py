"""Semantic controls run through robots, target HTML, optional terms link and policy probe."""

import httpx
import pytest

from web_openness.config import ScanConfig
from web_openness.pipeline import Scanner
from web_openness.probes import HomepageProbe, PolicySignalsProbe, RobotsProbe


@pytest.mark.parametrize("linked", [False, True], ids=["on_page", "linked_terms"])
@pytest.mark.parametrize(
    ("body", "scraping", "ai"),
    [
        pytest.param(
            "No part of this publication may be copied for the purpose of training an AI model.",
            None,
            "unqualified",
            id="negative-subject-content",
        ),
        pytest.param(
            "<p>Without prior consent, you must not do any of the following:</p>"
            "<ul><li>collect our data using spiders</li>"
            "<li>apply machine learning models to our materials</li></ul>",
            "qualified",
            "qualified",
            id="nested-list-with-consent",
        ),
        pytest.param(
            "<p>By accessing our collection you agree not to:</p>"
            "<p>5.1 sell our content;</p><p>5.14 use robots to collect our articles;</p>"
            "<p>5.16 use our articles to train large language models.</p>",
            "unqualified",
            "unqualified",
            id="numbered-paragraphs-share-explicit-scope",
        ),
        pytest.param(
            "<h3>Prohibited uses</h3><p>3.1 sell our publications</p>"
            "<p>4.1 use our content to train large language models</p>",
            None,
            None,
            id="new-numbered-section",
        ),
        pytest.param(
            "<p>You must not do the following:</p><p>1.1 use our data for commercial resale</p>"
            "<p>Data for open research</p>"
            "<p>1.4 use our material to train large language models</p>",
            None,
            None,
            id="unrelated-prose-resets-list",
        ),
        pytest.param(
            "<p>Prohibited activities</p><p>Use our content except for training AI models.</p>",
            None,
            None,
            id="ai-only-in-allowed-exception",
        ),
        pytest.param(
            "<p>You must not do the following:</p>"
            "<p>1.1 collect our data through automated means except for indexing.</p>",
            "qualified",
            None,
            id="limited-indexing-carveout",
        ),
        pytest.param(
            "<p>Example: By visiting the site you agree not to:</p>"
            "<ul><li>use our materials to train large language models</li></ul>",
            None,
            None,
            id="reported-list",
        ),
        pytest.param(
            "<p>Prohibited activities:</p><p>1.1 use our data to train artificial intelligence"
            + " " * 1900,
            None,
            None,
            id="unfinished-list-item-cannot-establish-scope",
        ),
        pytest.param(
            "<p>For authors</p><p>You agree not to:</p>"
            "<ul><li>using our data to train large language models</li></ul>",
            None,
            None,
            id="authors-list-not-visitors",
        ),
        pytest.param(
            "<h2>For reviewers</h2><h3>Permission required</h3>"
            "<p>Using our data to train AI models</p>",
            None,
            None,
            id="role-heading-is-not-reader-policy",
        ),
        pytest.param(
            "<h2>When you need permission</h2><p>Using our articles to train AI models</p>",
            None,
            "qualified",
            id="heading-and-immediate-paragraph",
        ),
        pytest.param(
            "<p>Activities requiring written consent:</p><ul><li>Scraping our data</li>"
            "<li>Using our content to develop artificial intelligence tools</li></ul>",
            "qualified",
            "qualified",
            id="flat-list-inherits-permission",
        ),
        pytest.param(
            "<p>Absent prior written consent, you may not do the following:</p>"
            "<ul><li>scrape our content for any purpose other than indexing it for a "
            "search engine, including purposes related to training a large language "
            "model</li></ul>",
            "qualified",
            "qualified",
            id="search-exception-does-not-swallow-later-restriction",
        ),
        pytest.param(
            "<h3>Prohibited activities</h3><p>Crawling this website</p>",
            "unqualified",
            None,
            id="prohibition-is-not-a-consent-exception",
        ),
        pytest.param(
            "<h2>Permission required</h2><h2>Open research</h2><p>Scraping our data</p>",
            None,
            None,
            id="unrelated-heading",
        ),
        pytest.param(
            "<section><p>Permission required</p></section>"
            "<section><p>Scraping our data</p></section>",
            None,
            None,
            id="new-section-cannot-inherit",
        ),
        pytest.param(
            "<h2>Permission required</h2><p>Using our data is permitted for AI training.</p>",
            None,
            None,
            id="positive-permission-under-heading",
        ),
        pytest.param(
            "<h2>Permission required</h2><p>Using your own data to train AI models</p>",
            None,
            None,
            id="wrong-material",
        ),
        pytest.param(
            "<nav><h2>Permission required</h2><p>Using our data to train AI models</p></nav>",
            None,
            None,
            id="navigation-not-operative-text",
        ),
        pytest.param(
            "<q><p>Permission required</p><p>Scraping our content</p></q>",
            None,
            None,
            id="reported-permission-heading",
        ),
        pytest.param(
            "You agree not to scrape these resources without written consent.",
            "qualified",
            None,
            id="undertaking-not-to-scrape",
        ),
        pytest.param(
            "Unless authorized in writing, you may not scrape our news.",
            "qualified",
            None,
            id="qualified-scraping",
        ),
        pytest.param(
            "Without limitation, you may not scrape this site.",
            "unqualified",
            None,
            id="without-limitation-is-not-an-exception",
        ),
        pytest.param(
            "You may not use our articles to train artificial intelligence models without consent.",
            None,
            "qualified",
            id="reader-and-training",
        ),
        pytest.param(
            "To the extent permitted by law, we prohibit any use of our data for AI training.",
            None,
            "qualified",
            id="operator-speaking-about-visitors",
        ),
        pytest.param(
            "You may not use our content for any machine learning purpose.",
            None,
            "unqualified",
            id="ml-use-not-necessarily-training",
        ),
        pytest.param(
            "Our data may not be used to train an artificial intelligence model.",
            None,
            "unqualified",
            id="passive-content-prohibition",
        ),
        pytest.param(
            "The materials may not be used for any artificial intelligence purposes.",
            None,
            "unqualified",
            id="passive-general-ai-use-not-training",
        ),
        pytest.param(
            "You may scrape the public archive. We allow AI training with attribution.",
            None,
            None,
            id="affirmative-permission-is-not-a-prohibition",
        ),
        pytest.param(
            "We do not use our visitors' private messages to train artificial intelligence models.",
            None,
            None,
            id="operator-privacy-promise-not-visitor-reuse",
        ),
        pytest.param(
            "<blockquote>You may not scrape the site.</blockquote>"
            "<p>Documentation: <code>You may not use our content to train AI models.</code></p>",
            None,
            None,
            id="quoted-policy-and-code",
        ),
        pytest.param(
            "A sample clause: “You may not scrape this site.” "
            "You may not claim that AI training is prohibited.",
            None,
            None,
            id="illustration-and-reported-prohibition",
        ),
        pytest.param(
            "You may not use our data to train volunteers at the artificial intelligence museum. "
            "Content may not be used for criticism of artificial intelligence.",
            None,
            None,
            id="ai-mentioned-but-not-object-of-training",
        ),
        pytest.param(
            "We prohibit use of our content except for any machine learning purpose.",
            None,
            None,
            id="ai-is-the-permitted-exception",
        ),
        pytest.param(
            "For reviewers: you must not use submitted manuscripts to train AI models.",
            None,
            None,
            id="confidential-review-not-reader-terms",
        ),
        pytest.param(
            "Scraping is not prohibited. Model training is permitted. Access costs five dollars.",
            None,
            None,
            id="negation-and-price-not-a-ban",
        ),
    ],
)
async def test_publisher_policy_controls(
    linked: bool, body: str, scraping: str | None, ai: str | None
) -> None:
    paths: list[str] = []
    origin = "https://example.org"
    target = "/reading" if linked else "/terms"

    def respond(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        paths.append(path)
        if path == "/robots.txt":
            return httpx.Response(200, text="User-agent: *\nAllow: /\n")
        if path == "/reading" and linked:
            text = '<a href="/terms">Terms of use</a>'
        else:
            assert path == "/terms"
            text = body
        return httpx.Response(200, headers={"content-type": "text/html"}, text=text)

    snap = await Scanner(
        ScanConfig(
            page_mode=True,
            request_budget=4,
            request_delay_seconds=0,
            transient_retry_limit=0,
            politeness_db_path=None,
        ),
        probes=(RobotsProbe(), HomepageProbe(), PolicySignalsProbe()),
        transport=httpx.MockTransport(respond),
    ).scan(origin + target)
    assert not snap.errors
    assert paths == (["/robots.txt", "/reading", "/terms"] if linked else ["/robots.txt", "/terms"])
    for key, expected in (("scraping", scraping), ("ai", ai)):
        result = snap.observations[f"legal.{key}_restrictions"]
        if expected is None:
            assert result.outcome == "no_evidence"
            assert result.value is None
        else:
            assert result.outcome == "observed"
            declarations = result.value["declarations"]
            assert {decl["source_url"] for decl in declarations} == {origin + "/terms"}
            assert {item.source_url for item in result.evidence} == {origin + "/terms"}
            assert all(("detail" in decl) == (expected == "qualified") for decl in declarations)
            if "any machine learning purpose" in body:
                assert {decl["rule"] for decl in declarations} == {
                    "machine_learning_use_restricted"
                }


async def test_partial_item_after_permission_heading_remains_unknown() -> None:
    """A completed list item can be evidence; a cut-off one can still change its meaning."""
    prefix = "<h2>Permission required</h2><p>Using our data to train AI models"
    complete = prefix + " is permitted for noncommercial research.</p>"
    paths = []

    def respond(request: httpx.Request) -> httpx.Response:
        paths.append(request.url.path)
        if request.url.path == "/robots.txt":
            return httpx.Response(200, text="User-agent: *\nAllow: /\n")
        assert request.url.path == "/terms"
        return httpx.Response(200, headers={"content-type": "text/html"}, text=complete)

    snap = await Scanner(
        ScanConfig(
            page_mode=True,
            max_response_bytes=len(prefix.encode()),
            request_budget=2,
            request_delay_seconds=0,
            transient_retry_limit=0,
            politeness_db_path=None,
        ),
        probes=(RobotsProbe(), HomepageProbe(), PolicySignalsProbe()),
        transport=httpx.MockTransport(respond),
    ).scan("https://example.org/terms")
    assert paths == ["/robots.txt", "/terms"]
    for key in ("legal.ai_restrictions", "legal.scraping_restrictions"):
        assert snap.observations[key].outcome == "error"
        assert snap.observations[key].value is None
