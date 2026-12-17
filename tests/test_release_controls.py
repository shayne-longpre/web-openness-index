"""Portable declaration excerpts and optional complete HTTP replays, never live HTTP."""

import hashlib
import importlib
import json
from pathlib import Path
from typing import Any
from urllib.parse import urljoin

import httpx
import pytest

from web_openness.config import ScanConfig
from web_openness.pipeline import Scanner
from web_openness.probes import HomepageProbe, MetadataProbe, RobotsProbe

ROOT = Path(__file__).resolve().parents[1]
PUBLIC = ROOT / "validation"
CASES = json.loads((PUBLIC / "crawler-followup.json").read_text())["cases"]


@pytest.mark.parametrize("case", CASES, ids=[row["source"] for row in CASES])
async def test_reviewed_page_and_rules(case: dict[str, Any]) -> None:
    page = case["url"]
    rules = urljoin(page, "/robots.txt")
    source = ROOT / "data/validation" / (case["source"] + "-inputs.json")
    for full in (False, True) if source.exists() else (False,):
        if full:
            raw = json.loads(source.read_text())
            assert [r["requested_url"] for r in raw] == [rules, page]
            assert [r["final_url"] for r in raw] == [rules, page]
            assert [r["status"] for r in raw] == [case["status"], 200]
            assert [r["truncated"] for r in raw] == [False, case["cap"]]
            assert [hashlib.sha256(r["text"].encode()).hexdigest() for r in raw] == case["hashes"]
            assert raw[1]["robots_tags"] == case["headers"]
            text, html = (r["text"] for r in raw)
        else:
            text = "\n".join(case["signals"])
            html = "<html>" + "".join(case["meta"])

        if case["cap"]:
            html = html.ljust(len(text.encode()) + 1)

        def respond(request: httpx.Request, text: str = text, html: str = html) -> httpx.Response:
            if str(request.url) == rules:
                return httpx.Response(case["status"], text=text)
            assert str(request.url) == page
            headers = [("X-Robots-Tag", h) for h in case["headers"]]
            # Replay the saved prefix as incomplete; never invent the missing tail.
            return httpx.Response(200, html=html + (" " if case["cap"] else ""), headers=headers)

        result = await Scanner(
            ScanConfig(
                page_mode=True,
                request_budget=2,
                request_delay_seconds=0,
                max_response_bytes=len(html.encode()) if case["cap"] else 1_000_000,
            ),
            probes=(RobotsProbe(), HomepageProbe(), MetadataProbe()),
            transport=httpx.MockTransport(respond),
        ).scan(page)
        assert [r.requested_url for r in result.requests] == [rules, page]
        preferences = result.observations["crawler.content_signals"]
        assert preferences.value == case["uses"]
        assert preferences.outcome == ("observed" if case["uses"] else "no_evidence")
        tags = result.observations["crawler.page_directives"]
        if case["cap"]:
            assert tags.value is None and tags.outcome == "error"
        else:
            assert tags.value == ({"meta": case["tags"]} if case["tags"] else {})
            assert tags.outcome == ("observed" if case["tags"] else "no_evidence")
        if full:  # The public excerpts above are not complete path rules.
            panel = result.observations["crawler.purpose_policies"].value
            assert [t for group in panel.values() for t in group["disallowed"]] == case["denied"]
            assert sum(len(g["allowed"]) + len(g["disallowed"]) for g in panel.values()) == 10


def test_live_predictions_preserve_miss_and_incomplete_response() -> None:
    original = (PUBLIC / "labels-release-check.json").read_bytes()
    report = json.loads((PUBLIC / "results-2026-12-16-release-check.json").read_text())
    assert report["labels_sha256"] == hashlib.sha256(original).hexdigest()
    assert report["counts"] == {"match": 11, "mismatch": 1, "unavailable": 1}
    assert {
        (r["case"], r["signal"], r["result"]) for r in report["results"] if r["result"] != "match"
    } == {
        ("disconnect-paid", "human.paywall_detected", "mismatch"),
        ("vike-docs", "crawler.page_directives", "unavailable"),
    }


def test_cookie_notice_does_not_overrule_received_marker() -> None:
    frozen = (PUBLIC / "labels-cookie-notice.json").read_bytes()
    report = json.loads((PUBLIC / "results-2026-12-16-cookie-notice.json").read_text())
    assert report["labels_sha256"] == hashlib.sha256(frozen).hexdigest()
    (row,) = report["results"]
    assert row["expected_value"] == ["akamai"] and row["result"] == "mismatch"
    assert row["actual_value"] == ["cloudflare"]


async def test_ranked_pilot_keeps_denials_in_the_denominator(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    report = json.loads((PUBLIC / "ranked-rules-pilot.json").read_text())
    rows = report["rows"]
    assert len(rows) == len({r["rank"] for r in rows}) == len({r["host"] for r in rows}) == 29
    assert {r["status"] for r in rows if r["excluded"] is None} == {403, 503}
    for band in report["bands"]:
        lo, hi = band["ranks"]
        cases = [r for r in rows if lo <= r["rank"] <= hi]
        known = [r["excluded"] for r in cases if r["excluded"] is not None]
        assert len(cases) == band["attempted"] == band["comparable"] + band["unavailable"]
        assert len(known) == band["comparable"]
        assert band["any_excluded"] == {k: sum(v[k] > 0 for v in known) for k in known[0]}
    monkeypatch.syspath_prepend(str(ROOT / "scripts"))
    pilot = importlib.import_module("replay_ranked_rules")
    if pilot.LIST.is_file() and (pilot.CAPTURES / "release-check/capture.json").is_file():
        assert await pilot.pilot() == report


async def test_ranked_replay_does_not_count_a_challenge_as_open(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.syspath_prepend(str(ROOT / "scripts"))
    pilot = importlib.import_module("replay_ranked_rules")
    url = "https://example.org/robots.txt"
    text = "User-agent: *\nAllow: /"
    record = {
        "requested_url": url,
        "final_url": url,
        "observed_at": "2026-12-16T00:00:00Z",
        "error": None,
        "truncated": False,
        "status": 200,
        "headers": {"content-type": "text/plain", "cf-mitigated": "challenge"},
        "text": text,
        "sha256": hashlib.sha256(text.encode()).hexdigest(),
    }
    assert (await pilot.replay(1, record))["excluded"] is None
    record["headers"] = {"content-type": "text/plain"}
    assert set((await pilot.replay(1, record))["excluded"].values()) == {0}
