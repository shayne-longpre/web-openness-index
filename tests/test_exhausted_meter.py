"""Paid exhaustion is a claim by a notice, not a session counter or a generic paywall."""

import json
from html import escape
from pathlib import Path
from typing import Any

import httpx
import pytest

from web_openness.config import ScanConfig
from web_openness.meter_notice import MARKER
from web_openness.pipeline import Scanner
from web_openness.probes import HomepageProbe, PageSignalsProbe, RobotsProbe
from web_openness.probes.page_signals import PageSignalsHTMLParser

NOTICE = "<h3>You\u2019ve reached your free article limit.</h3>"
PRICE = "<p>$2 for 4 weeks</p>"
ACTION = "<button>Subscribe</button>"
VALIDATION = Path(__file__).resolve().parents[1] / "validation"
ARTIFACTS = [
    case
    for name in ("exhausted-meter-artifacts.json", "operator-article-meter-artifacts.json")
    for case in json.loads((VALIDATION / name).read_text())["cases"]
]


@pytest.mark.parametrize("case", ARTIFACTS, ids=lambda case: case["case"])
async def test_published_notice_text_in_reconstructed_blocks(case: dict[str, Any]) -> None:
    blocks = "".join(f"<{tag}>{escape(text)}</{tag}>" for tag, text in case["blocks"])
    paths: list[str] = []

    def respond(request: httpx.Request) -> httpx.Response:
        paths.append(request.url.path)
        if request.url.path == "/robots.txt":
            return httpx.Response(200, text="User-agent: *\nAllow: /\n")
        assert request.url.path == "/notice"
        return httpx.Response(
            200, headers={"Content-Type": "text/html"}, text=f"<aside>{blocks}</aside>"
        )

    snap = await Scanner(
        ScanConfig(
            page_mode=True, request_budget=2, request_delay_seconds=0, politeness_db_path=None
        ),
        probes=(RobotsProbe(), HomepageProbe(), PageSignalsProbe()),
        transport=httpx.MockTransport(respond),
    ).scan("https://example.org/notice")
    assert paths == ["/robots.txt", "/notice"] and not snap.errors
    actual = snap.observations["human.paywall_detected"]
    if case["expect_meter_paid_offer"]:
        assert actual.outcome == "observed"
        assert actual.value["markers"] == [MARKER]
        assert {e.source_url for e in actual.evidence} == {"https://example.org/notice"}
    else:
        assert actual.outcome == "no_evidence" and actual.value is None


@pytest.mark.parametrize(
    "html",
    [
        "<section>" + NOTICE + ACTION + PRICE + "</section>",
        "<div><p>You have zero free stories remaining.</p><p>Subscribe for unlimited access</p>"
        "<p>After the trial your card will be charged.</p></div>",
    ],
)
def test_completed_positive_offer(html: str) -> None:
    parser = PageSignalsHTMLParser()
    parser.feed(html)
    assert parser.meter_notice.found and not parser.purchase_notice.found


@pytest.mark.parametrize(
    "condition",
    [
        'amp-access="NOT access"',
        "amp-access-hide",
        'subscriptions-section="content-not-granted"',
        'subscriptions-display="NOT granted"',
    ],
)
def test_amp_entitlement_templates_are_not_observed_meter_state(condition: str) -> None:
    # AMP selects the branch after authorization. Neither the offer nor a remaining
    # count in that branch is evidence about the anonymous reader's current state.
    parser = PageSignalsHTMLParser()
    offer = "<aside>" + NOTICE + ACTION + PRICE + "</aside>"
    parser.feed(f"<article><section {condition}>{offer}</section>")
    assert not parser.meter_notice.found
    parser.feed(f"<div {condition}><p>You have 1 free article left</p></div>{offer}</article>")
    assert parser.meter_notice.found


@pytest.mark.parametrize(
    ("term", "expected"),
    [
        ("1¢ for 1 month", True),
        ("Only 0¢ for 1 month", False),
        ("Only 00¢ for 1 month", False),
        ("Only -95¢ for 1 month", False),
        ("Only 95¢ for 0 months", False),
        ("Only 95¢", False),
        ("Save 95¢ for 1 month", False),
        ("It might be only 95¢ for 1 month", False),
        ("Only 95¢ for 1 month if you upgrade", False),
        ("0¢ for the first 3 months renews at $10/mo", False),
        ("10¢ for the first 3 months renews at $0/mo", False),
        ("10¢ for the first 3 months may renew at $10/mo", False),
        ("10¢ for the first 3 months renews at $10/mo only if you upgrade", False),
    ],
)
def test_only_an_affirmative_nonzero_term_price_counts(term: str, expected: bool) -> None:
    parser = PageSignalsHTMLParser()
    parser.feed("<aside>" + NOTICE + ACTION + "<p>" + term + "</p></aside>")
    assert parser.meter_notice.found is expected


@pytest.mark.parametrize(
    ("disclosure", "expected"),
    [
        ("Your card will be charged $3.50 after your trial ends.", True),
        ("Your card will be charged 30 days after registration.", True),
        ("Your card will be charged $0.", False),
        ("Your card will be charged $0.00 after the trial ends.", False),
        ("After your trial your card will be charged zero dollars.", False),
        ("Do not assume your card will be charged.", False),
        ("Your card will not be charged after your trial ends.", False),
        ("If you upgrade later, your card will be charged $3.", False),
        ("Your card will be charged $3 only if you choose to upgrade.", False),
        ("Your card will be charged $3? No.", False),
        ("Example. Your card will be charged $3.", False),
        ("Your card will be charged 12 days from signup. This test charge is zero.", False),
    ],
)
def test_exhaustion_and_subscribe_action_do_not_imply_a_charge(
    disclosure: str, expected: bool
) -> None:
    parser = PageSignalsHTMLParser()
    parser.feed("<div>" + NOTICE + ACTION + "<p>" + disclosure + "</p></div>")
    assert parser.meter_notice.found is expected


@pytest.mark.parametrize(
    "html",
    [
        "<div>" + NOTICE + ACTION + "</div>",
        "<div>" + NOTICE + PRICE + "</div>",
        "<div>" + PRICE + ACTION + "</div>",
        # A Newspack-style offer states an allowance, not this reader's remaining balance.
        "<aside><h3>Unlock this article</h3><p>Get 3 free articles per month with an account.</p>"
        + PRICE
        + ACTION
        + "</aside>",
        "<div>" + NOTICE + ACTION + "<p>$0 for 3 months</p></div>",
        "<div>" + NOTICE + ACTION + PRICE + "<p>Register for free to continue reading</p></div>",
        "<div>" + NOTICE + ACTION + PRICE + "<button>Create a free account</button></div>",
        "<div>" + NOTICE + ACTION + PRICE + "<p>You have 3 free articles remaining</p></div>",
        "<aside>"
        + NOTICE
        + ACTION
        + PRICE
        + "</aside><div><p>You have 1 free article left</p></div>",
        "<div><blockquote>" + NOTICE + "</blockquote>" + ACTION + PRICE + "</div>",
        "<div><h3>If you've reached your article limit, subscribe.</h3>"
        + ACTION
        + PRICE
        + "</div>",
        "<div><span hidden>" + NOTICE + "</span>" + ACTION + PRICE + "</div>",
        "<div><span style='display:none'>" + NOTICE + "</span>" + ACTION + PRICE + "</div>",
        "<div><template>" + NOTICE + "</template>" + ACTION + PRICE + "</div>",
        "<dialog>" + NOTICE + ACTION + PRICE + "</dialog>",
        "<details><summary>Example notice</summary><div>"
        + NOTICE
        + ACTION
        + PRICE
        + "</div></details>",
        "<div>" + NOTICE + "</div><div>" + ACTION + PRICE + "</div>",
        "<div>" + NOTICE + "<aside>" + ACTION + PRICE + "</aside></div>",
        "<div>" + NOTICE + "<footer>" + ACTION + PRICE + "</footer></div>",
        "<div>" + NOTICE + ACTION + "<p>$2 for 4 weeks",
        "<div>" + NOTICE + ACTION + PRICE,
        "<div>" + NOTICE + ACTION + "<p>other content</p>" * 35 + PRICE + "</div>",
        "<div>"
        + NOTICE
        + "<p>"
        + "unrelated page copy " * 175
        + "</p>"
        + ACTION
        + PRICE
        + "</div>",
    ],
)
def test_no_paid_exhaustion_from_ambiguous_incomplete_or_unrelated_text(html: str) -> None:
    parser = PageSignalsHTMLParser()
    parser.feed(html)
    assert not parser.meter_notice.found
