"""Replay frozen labels through the HTTP collector. No live requests."""

import gzip
import hashlib
import json
from collections import Counter
from pathlib import Path
from typing import Any

import httpx
import pytest

from web_openness.config import ScanConfig
from web_openness.pipeline import Scanner
from web_openness.probes import HomepageProbe, RobotsProbe
from web_openness.probes.static_access import StaticAccessProbe

ROOT = Path(__file__).resolve().parents[1]
CAPTURES = ROOT / "data/validation/static-pilot-2026-12-17"
PANEL = json.loads((ROOT / "validation/reuse-panel.json").read_text())


def test_reuse_panel_coverage() -> None:
    assert len({case["host"] for case in PANEL}) == len(PANEL) == 21
    assert Counter(
        next(iter(value)) if value else "skip" if value is None else "negative"
        for value in (case["expected"] for case in PANEL)
    ) == {
        "license_hints": 4,
        "content_signal_template": 4,
        "tdm_reservation": 2,
        "payment_page_links": 1,
        "content_usage": 1,
        "negative": 6,
        "skip": 3,
    }


@pytest.mark.parametrize("case", PANEL, ids=[item["host"] for item in PANEL])
@pytest.mark.parametrize(
    "full",
    [
        False,
        pytest.param(
            True,
            marks=pytest.mark.skipif(
                not CAPTURES.is_dir(), reason="private pilot responses not installed"
            ),
        ),
    ],
    ids=["excerpt", "capture"],
)
async def test_reuse_panel(case: dict[str, Any], full: bool) -> None:
    origin = f"https://{case['host']}/"
    urls = [origin + "robots.txt"]
    if "page" in case:
        urls.append(origin)
    records = []
    if full:
        with gzip.open(CAPTURES / (case["host"] + ".json.gz")) as handle:
            records = json.load(handle)["requests"]
    seen: list[str] = []

    def respond(request: httpx.Request) -> httpx.Response:
        index = len(seen)
        seen.append(str(request.url))
        assert request.method == "GET" and urls[index] == seen[-1]
        label = case["page" if index else "robots"]
        headers = label["headers"]
        body = label["excerpt"]
        if full:
            row = records[index]
            assert not row["truncated"] and not row["error"]
            assert (row["url"], row["at"], row["status"]) == (
                urls[index],
                label["at"],
                label["status"],
            )
            assert headers.items() <= row["headers"].items()
            headers, body = row["headers"], row["text"]
            assert hashlib.sha256(body.encode()).hexdigest() == label["sha256"] == row["sha256"]
            assert all(line in body for line in label["excerpt"].splitlines())
        elif index:
            tag = "body" if label["status"] == 402 else "head"
            body = f"<html><{tag}>{body}</{tag}></html>"
        return httpx.Response(label["status"], content=body.encode(), headers=headers)

    snapshot = await Scanner(
        ScanConfig(
            page_mode=True,
            request_budget=2,
            request_delay_seconds=0,
            max_response_bytes=1_500_000,
            max_redirects=0,
            transient_retry_limit=0,
            politeness_db_path=None,
        ),
        probes=(RobotsProbe(), HomepageProbe(), StaticAccessProbe()),
        transport=httpx.MockTransport(respond),
    ).scan(origin)
    assert seen == urls
    assert not any(error.probe == "static_access" for error in snapshot.errors)
    reuse = snapshot.observations["crawler.reuse_declarations"]
    expected = case["expected"]
    assert reuse.value == expected
    assert reuse.outcome == (
        "skipped" if expected is None else "observed" if expected else "no_evidence"
    )
    assert [e.source_url for e in reuse.evidence] == urls[: case["cited"]]
    if full:
        assert [e.content_sha256 for e in reuse.evidence] == [
            row["sha256"] for row in records[: case["cited"]]
        ]
