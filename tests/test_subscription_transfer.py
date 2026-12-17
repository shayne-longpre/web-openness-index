"""Keep declarations, the article's access tier and URL-level guesses separate."""

import hashlib
import json
from pathlib import Path
from typing import Any
from urllib.parse import urljoin

import httpx
import pytest

from web_openness.config import ScanConfig
from web_openness.models import Observation
from web_openness.pipeline import Scanner
from web_openness.probes import HomepageProbe, PageSignalsProbe, RobotsProbe
from web_openness.probes.page_signals import MAX_JSON_LD_CHARS

ROOT = Path(__file__).resolve().parents[1]
RECORDS = ROOT / "validation"
PANEL = json.loads((RECORDS / "subscription-transfer.json").read_text())
PAGE = "https://press.test/episode"
FIELD = "economic.subscription_required"


def script(node: object) -> str:
    return f'<script type="application/ld+json">{json.dumps(node)}</script>'


async def scan(page: str, html: str) -> dict[str, Observation]:
    visits = []

    def respond(request: httpx.Request) -> httpx.Response:
        visits.append(str(request.url))
        if request.url.path == "/robots.txt":
            return httpx.Response(200, text="User-agent: *\nAllow: /")
        return httpx.Response(200, html=html)

    result = await Scanner(
        ScanConfig(
            page_mode=True, request_budget=2, request_delay_seconds=0, politeness_db_path=None
        ),
        probes=(RobotsProbe(), HomepageProbe(), PageSignalsProbe()),
        transport=httpx.MockTransport(respond),
    ).scan(page)
    assert visits == [urljoin(page, "/robots.txt"), page] and not result.errors
    return result.observations


def saved_body(path: Path, case: dict[str, Any]) -> str:
    page = json.loads(path.read_text())[-1]
    assert page["status"] == 200 and not page["truncated"]
    assert page["final_url"] == case["url"]
    html = str(page["text"])
    assert hashlib.sha256(html.encode()).hexdigest() == case["sha256"]
    return html


@pytest.mark.parametrize("case", PANEL["archives"], ids=lambda c: c["url"].split("/")[2])
async def test_original_archived_work_projections(case: dict[str, Any]) -> None:
    # These public inputs retain only the relevant keys, not entire publisher pages.
    obs = (await scan(case["url"], script(case["work"])))[FIELD]
    assert obs.outcome == case["outcome"] == "observed"
    assert obs.value is case["value"] is case["expected"] is False


@pytest.mark.parametrize("case", PANEL["live"], ids=lambda c: c["case"])
async def test_paywall_is_not_a_subscription_declaration(case: dict[str, Any]) -> None:
    url = case["url"]
    paid = case["articlePaywall"] == "subscriber"
    assert case["isAccessibleForFree"] is not paid
    article = {
        "@type": "Article",
        "@id": url + "#article",
        "url": url,
        "mainEntityOfPage": {"@id": url},
        "isAccessibleForFree": not paid,
    }
    webpage = {"@type": "WebPage", "@id": url, "url": url}
    bodies = [script({"@context": "https://schema.org", "@graph": [article, webpage]})]
    path = ROOT / "data/validation" / case["capture"] / (case["case"] + "-inputs.json")
    if path.is_file():
        html = saved_body(path, case)
        assert f'"articlePaywall":"{case["articlePaywall"]}"' in html
        assert "requiresSubscription" not in html
        bodies.append(html)
    for body in bodies:
        result = await scan(url, body)
        assert result[FIELD].outcome == case["subscription_outcome"] == "no_evidence"
        assert result[FIELD].value is None
        wall = result["human.paywall_detected"]
        assert wall.outcome == ("observed" if paid else "no_evidence")
        assert (wall.value or {}).get("markers", []) == case["paywall_markers"]


@pytest.mark.parametrize("case", PANEL["videos"], ids=lambda c: c["case"])
async def test_library_video_miss_and_prospective_holdout(case: dict[str, Any]) -> None:
    wrapper, video = case["scripts"]
    first = case["case"] == "evolve-declaration"
    assert case["original_outcome"] == ("error" if first else "observed")
    assert case["original_value"] is (None if first else True)
    if first:
        lead = PANEL["discovery"]["fragments"][1]
        assert case["url"] == lead["source_page"] and lead["requiresSubscription"] is True
    media = script({**video, "description": "First line.BREAKSecond line."})
    bodies = [script(wrapper) + media.replace("BREAK", "\n" * case["description_raw_linefeeds"])]
    path = ROOT / "data/validation" / case["capture"] / (case["case"] + "-inputs.json")
    if path.is_file():
        html = saved_body(path, case)
        assert html.count('"requiresSubscription" : true') == 1
        bodies.append(html)
    for body in bodies:
        result = (await scan(case["url"], body))[FIELD]
        assert result.outcome == case["replay_outcome"] == "observed"
        assert result.value is case["replay_value"] is case["expected"] is True


async def test_teaser_url_prediction_stays_wrong_without_a_declaration() -> None:
    case = json.loads((RECORDS / "dec5-work-observations.json").read_text())["observations"][0]
    direct = json.loads((RECORDS / "results-2026-11-29-work-subscription-direct.json").read_text())
    label = next(r for r in direct["results"] if r["case"] == case["case"] == "dailymotion-teaser")
    assert label["result"] == "mismatch" and label["expected_value"] is False
    html = f'<title>Dailymotion</title><link rel="canonical" href="{case["url"]}">'
    path = ROOT / "data/validation/work-subscription-2026-11-29/dailymotion-teaser-inputs.json"
    if path.is_file():
        html = saved_body(path, case)
        assert "ld+json" not in html.lower() and "requiressubscription" not in html.lower()
    result = (await scan(case["url"], html))[FIELD]
    assert result.outcome == label["actual_outcome"] == "no_evidence" and result.value is None


@pytest.mark.parametrize("ref", [True, False])
@pytest.mark.parametrize(
    "other", [{"url": PAGE + "/other"}, {"mainEntityOfPage": {"url": PAGE + "/other"}}]
)
async def test_a_primary_link_cannot_override_another_works_address(
    ref: bool, other: dict[str, object]
) -> None:
    work = {"@id": "#film", "@type": "VideoObject", **other, "requiresSubscription": True}
    page = {"@type": "WebPage", "url": PAGE, "mainEntity": {"@id": "#film"} if ref else work}
    html = script([page, work] if ref else page)
    result = (await scan(PAGE, html))[FIELD]
    assert result.outcome == "error" and result.value is None


@pytest.mark.parametrize("first", [True, False])
async def test_named_work_survives_unrelated_data_in_any_order(first: bool) -> None:
    film = {"@type": "VideoObject", "mainEntityOfPage": {"url": PAGE}, "requiresSubscription": True}
    foreign = {
        "@context": "https://example.org",
        "@graph": [{**film, "requiresSubscription": False}],
    }
    unrelated = {"@type": "VideoObject", "requiresSubscription": False}
    comparison = [film, unrelated, foreign]
    result = (await scan(PAGE, script(comparison if first else comparison[::-1])))[FIELD]
    assert result.outcome == "observed" and result.value is True


@pytest.mark.parametrize(
    "value", [[], {"@context": "https://example.org", "@type": "MediaSubscription"}]
)
async def test_no_positive_from_empty_or_foreign_values(value: object) -> None:
    html = script({"@type": "Article", "requiresSubscription": value})
    result = (await scan(PAGE, html))[FIELD]
    assert result.outcome == "error" and result.value is None


@pytest.mark.parametrize(
    "declaration,expected",
    [
        (["False", False], "observed"),
        ({"@id": "https://schema.org/False"}, "observed"),
        (["true", {"@id": "http://schema.org/True"}], "no_evidence"),
        ([False, True], "error"),
        ([False, "not sure"], "error"),
        ({"@id": "https://other.example/False"}, "error"),
        ([], "error"),
    ],
)
async def test_free_access_is_independent_of_a_subscription(
    declaration: object, expected: str
) -> None:
    html = script(
        {"@type": "Article", "isAccessibleForFree": declaration, "requiresSubscription": False}
    )
    result = await scan(PAGE, html)
    assert result["human.paywall_detected"].outcome == expected
    assert result[FIELD].value is False


@pytest.mark.parametrize("first,second", [("false", "true"), ("true", "false")])
async def test_duplicate_keys_are_not_last_value_wins(first: str, second: str) -> None:
    raw = (
        f'{{"@type":"AudioObject","requiresSubscription":{first},"requiresSubscription":{second}}}'
    )
    result = (await scan(PAGE, f'<script type="application/ld+json">{raw}</script>'))[FIELD]
    assert result.outcome == "error" and result.value is None


@pytest.mark.parametrize("closed", [True, False])
async def test_an_incomplete_second_script_cannot_confirm_the_first(closed: bool) -> None:
    html = script({"@type": "VideoObject", "requiresSubscription": True})
    html += '<script type="application/ld+json">'
    if closed:
        html += " " * MAX_JSON_LD_CHARS
    html += '{"@type":"VideoObject","requiresSubscription":false}'
    if closed:
        html += "</script>"
    result = (await scan(PAGE, html))[FIELD]
    assert result.outcome == "error" and result.value is None


def recording(
    url: str,
    *,
    title: str = "Interview - Radio",
    site: str = "https://press.test/",
    extra: dict[str, object] | None = None,
    reverse: bool = False,
) -> str:
    page = {"@type": "WebPage", "url": url, "name": title, **(extra or {})}
    publisher = {"@type": "WebSite", "url": site, "name": "Radio"}
    media = {"@type": "AudioObject", "name": "Interview", "requiresSubscription": True}
    scripts = [script({"@graph": [page, publisher]}), script(media)]
    return "".join(reversed(scripts) if reverse else scripts)


@pytest.mark.parametrize("reverse", [True, False])
@pytest.mark.parametrize("title", ["Interview", "Interview - Radio", "Interview | Radio"])
async def test_one_media_work_must_match_the_page_title(reverse: bool, title: str) -> None:
    result = (await scan(PAGE, recording(PAGE, title=title, reverse=reverse)))[FIELD]
    assert result.outcome == "observed" and result.value is True


@pytest.mark.parametrize(
    "html",
    [
        recording(PAGE, title="Review of Interview - Radio"),
        recording(PAGE, title="Interview - Other broadcaster"),
        recording(PAGE + "/other"),
        recording(PAGE, site="https://other.test/"),
        recording(PAGE) + script({"@type": "WebSite", "url": "https://press.test/", "name": "B"}),
        recording(PAGE, extra={"requiresSubscription": False}),
        recording(PAGE) + script({"@type": "VideoObject", "name": "Other"}),
    ],
)
async def test_no_inference_from_a_related_recording_or_conflicting_wrapper(html: str) -> None:
    result = (await scan(PAGE, html))[FIELD]
    assert result.outcome == "error" and result.value is None


@pytest.mark.parametrize("key", ["description", "articleBody", "text"])
async def test_prose_breaks_do_not_discard_a_valid_negative(key: str) -> None:
    node = {"@type": "VideoObject", "requiresSubscription": False, key: 'Quoted "line" BREAKnext'}
    html = script(node).replace("BREAK", "\n\r\t")
    result = (await scan(PAGE, html))[FIELD]
    assert result.outcome == "observed" and result.value is False


@pytest.mark.parametrize(
    "bad",
    [
        '"requiresSubscription":"true\n"',
        '"requiresSubscription":true,"@id":"#a\tb"',
        '"requiresSubscription":true,"url":"https://press.test/\nepisode"',
        '"requiresSubscription":true,"name":"Line\nbreak"',
        '"requiresSubscription":true,"description":"Line\x00break"',
        '"requiresSubscription":true,"requiresSubscription":false',
    ],
)
async def test_recovering_prose_does_not_repair_other_errors(bad: str) -> None:
    payload = '{"@type":"VideoObject","text":"A\nB",' + bad + "}"
    result = (await scan(PAGE, f'<script type="application/ld+json">{payload}</script>'))[FIELD]
    assert result.outcome == "error" and result.value is None
