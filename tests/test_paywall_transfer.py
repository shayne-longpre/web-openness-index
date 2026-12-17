"""Test what the logged-out HTML actually declares, not whether reading is possible."""

import hashlib
import json
from pathlib import Path
from urllib.parse import urljoin

import httpx
import pytest

from web_openness.config import ScanConfig
from web_openness.models import Observation
from web_openness.pipeline import Scanner
from web_openness.probes import HomepageProbe, PageSignalsProbe, RobotsProbe

ROOT = Path(__file__).resolve().parents[1]
PANEL = json.loads((ROOT / "validation/paywall-transfer.json").read_text())
CASES = PANEL["cases"]


def test_initial_misses_and_ambiguous_cases_are_retained() -> None:
    assert {k for k, v in CASES.items() if v["original"] != v["expected"]} == {
        "tangle-friday",
        "habitat-article",
    }
    assert CASES["africa-paid"]["original"] == ["text:subscription-notice"]
    assert CASES["africa-free"]["original"] == []
    assert CASES["aapc-meter"]["original"] == ["dom:paywall"]
    assert CASES["habitat-index"]["original"] is None


async def scan(
    html: str,
    *,
    page: str = "https://example.org/story",
    rules: str = "User-agent: *\nAllow: /",
    clipped: bool = False,
) -> Observation:
    robots = urljoin(page, "/robots.txt")
    calls = []

    def respond(request: httpx.Request) -> httpx.Response:
        assert "cookie" not in request.headers
        calls.append(str(request.url))
        if str(request.url) == robots:
            return httpx.Response(200, text=rules)
        assert str(request.url) == page
        # Replay only the recorded prefix of a clipped response. One extra byte
        # recreates the cutoff, not the unknown remainder of the publisher's HTML.
        return httpx.Response(200, html=html + (" " if clipped else ""))

    result = await Scanner(
        ScanConfig(
            page_mode=True,
            request_budget=2,
            request_delay_seconds=0,
            max_response_bytes=500_000,
            politeness_db_path=None,
        ),
        probes=(RobotsProbe(), HomepageProbe(), PageSignalsProbe()),
        transport=httpx.MockTransport(respond),
    ).scan(page)
    assert calls == [robots, page]
    if clipped:
        assert len(result.errors) == 1 and "truncated" in result.errors[0].message
    else:
        assert not result.errors
    item = result.observations["human.paywall_detected"]
    assert [e.source_url for e in item.evidence] == [page]
    return item


@pytest.mark.parametrize("name", CASES)
async def test_publisher_transfer(name: str) -> None:
    case = CASES[name]
    page, expected = case["url"], case["expected"]
    targets = json.loads((ROOT / "validation" / PANEL["prelabels"]).read_text())
    assert [t["url"] for t in targets if t["id"] == name] == [page]
    clipped = expected is None
    html = case["html"].ljust(500_000) if clipped else case["html"]
    item = await scan(html, page=page, clipped=clipped)
    assert item.outcome == ("error" if clipped else "observed" if expected else "no_evidence")
    assert item.value == ({"detected": True, "markers": expected} if expected else None)
    if name in {"tangle-friday", "habitat-article", "aapc-meter"}:
        assert item.confidence == "possible"

    # On a machine retaining the originals, replay the complete pair of responses.
    path = ROOT / "data/validation" / case["capture"] / f"{name}-inputs.json"
    if path.exists():
        manifest = json.loads(path.with_name("capture.json").read_text())
        assert manifest["code_sha256"] == PANEL["capture_code_sha256"]
        entry = next(c for c in manifest["cases"] if c["id"] == name)
        snapshot = json.loads((ROOT / entry["snapshot"]).read_text())
        before = snapshot["observations"]["human.paywall_detected"]
        assert (before["value"] or {}).get("markers", []) == (case["original"] or [])
        assert (before["outcome"] == "error") is clipped
        rules, article = json.loads(path.read_text())
        for row, url in [(rules, urljoin(page, "/robots.txt")), (article, page)]:
            assert row["requested_url"] == row["final_url"] == url
            assert row["status"] == 200 and not row["error"]
            assert hashlib.sha256(row["text"].encode()).hexdigest() == row["sha256"]
        assert not rules["truncated"] and article["truncated"] is clipped
        assert article["sha256"] == case["sha256"]
        full = await scan(article["text"], page=page, rules=rules["text"], clipped=clipped)
        assert full.evidence[0].content_sha256 == case["sha256"]
        assert (full.outcome, full.value) == (item.outcome, item.value)
        assert full.confidence == item.confidence


_LIMIT = "<h3>You have reached your free story limit.</h3>"
_BUY = "<p>To read this story, <b>buy</b> a day pass.</p>"
_CTA = "<p>Subscribe to unlock the rest of this post.</p>"
_READ = "<button>Read this post</button>"
_PRICE = "<p>£9 per month</p>"


@pytest.mark.parametrize(
    ("html", "marker"),
    [
        ("<aside>" + _LIMIT + _BUY + "</aside>", "text:meter-purchase-prompt"),
        ("<section>" + _CTA + _READ + _PRICE + "</section>", "text:membership-offer"),
        ("<h2>Subscribe to <em>continue</em> reading!</h2>", "text:subscription-notice"),
        ('<a href="/subscribe">Subscribe to continue reading</a>', "text:subscription-notice"),
        (
            "<p>This is a preview of subscription content, "
            "<a>log in via an institution</a> to check access.</p>",
            "text:subscription-notice",
        ),
    ],
)
async def test_access_notice_transfers_across_wording_and_markup(html: str, marker: str) -> None:
    assert (await scan(html)).value == {"detected": True, "markers": [marker]}


@pytest.mark.parametrize(
    "html",
    [
        "<aside>" + _LIMIT + "</aside><aside>" + _BUY + "</aside>",
        "<section hidden>" + _LIMIT + _BUY + "</section>",
        "<div>" + _LIMIT + _BUY + "<p>Create a free account</p></div>",
        "<aside>" + _LIMIT + _BUY.replace("this story", "our newsletter") + "</aside>",
        "<aside>" + _LIMIT + _BUY.replace("buy", "do not buy") + "</aside>",
        "<aside>" + _LIMIT + _BUY,
        "<div>" + _READ + _PRICE + "</div>",
        "<div>" + _CTA + _READ + "</div>",
        "<div>" + _CTA + _READ + "<p>£0 per month</p></div>",
        "<div>" + _CTA + _READ + "<h2>Keep reading for less than a minute</h2></div>",
        "<div>" + _CTA + _READ + _PRICE + "<p>No payment required</p></div>",
        "<div>" + _CTA + _READ + _PRICE + "<p>Register for free</p></div>",
        "<div>" + _CTA + _PRICE + "<aside>" + _READ + "</aside></div>",
        "<blockquote>" + _CTA + _READ + _PRICE + "</blockquote>",
        "<p>Subscribe to continue reading <strong>for free</strong>.</p>",
        "<p>Do not <b>subscribe to read the full story</b>.</p>",
        "<p>Do not <a>subscribe to read the full story</a>.</p>",
        "<p>Do not <strong><a>subscribe to continue reading</a></strong>.</p>",
        "<p><span><a>Subscribe to continue reading</a></span> for free.</p>",
        "<p>Subscribe to continue reading is an example of a paywall message.</p>",
    ],
)
async def test_an_ad_or_ambiguous_instruction_is_not_a_paywall(html: str) -> None:
    assert (await scan(html)).outcome == "no_evidence"
