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
