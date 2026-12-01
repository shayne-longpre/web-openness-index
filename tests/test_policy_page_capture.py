"""Exercise the two-request pilot profile without contacting a publisher."""

import hashlib
import importlib
import json
from dataclasses import replace
from pathlib import Path

import httpx
import pytest

from web_openness.config import ScanConfig
from web_openness.pipeline import Scanner
from web_openness.probes.base import Probe


async def test_policy_page_profile_does_not_follow_other_terms(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "scripts"))
    tool = importlib.import_module("capture_validation")
    paths: list[str] = []

    def serve(request: httpx.Request) -> httpx.Response:
        paths.append(request.url.path)
        if request.url.path == "/robots.txt":
            return httpx.Response(200, text="User-agent: *\nAllow: /")
        assert request.url.path == "/article-policy/"
        return httpx.Response(
            200,
            headers={"content-type": "text/html"},
            text='<p>Welcome, readers.</p><a href="/other-terms">Terms of use</a>',
        )

    def scanner(config: ScanConfig, *, probes: tuple[Probe, ...]) -> Scanner:
        assert config.request_budget == 2 and config.transient_retry_limit == 0
        assert config.max_redirects == 0
        local = replace(config, request_delay_seconds=0, politeness_db_path=None)
        return Scanner(local, probes=probes, transport=httpx.MockTransport(serve))

    monkeypatch.setattr(tool, "Scanner", scanner)
    dest = tmp_path / "policy-case"
    await tool.capture(
        [{"id": "one", "url": "https://example.org/article-policy/"}], dest, policy_page=True
    )
    case = json.loads((dest / "capture.json").read_text())["cases"][0]
    assert "failure" not in case, case.get("failure")
    snapshot = json.loads(Path(case["snapshot"]).read_text())["observations"]
    assert paths == ["/robots.txt", "/article-policy/"]
    assert snapshot["legal.scraping_restrictions"]["outcome"] == "skipped"


def test_published_html_comparisons_keep_skips_and_replays_distinct() -> None:
    data = Path(__file__).resolve().parents[1] / "validation"
    for name, cohort, mode, counts in (
        ("policy-html-pair", "policy-html-pair", "live_capture", {"match": 2, "unavailable": 2}),
        ("policy-html-v3-replay", "policy-html-pair", "offline_http_replay", {"match": 4}),
        (
            "policy-html-confirmation",
            "policy-html-confirmation",
            "live_capture",
            {"unavailable": 2},
        ),
    ):
        report = json.loads((data / f"results-2026-12-01-{name}.json").read_text())
        labels = (data / f"labels-2026-12-01-{cohort}.json").read_bytes()
        assert report["labels_sha256"] == hashlib.sha256(labels).hexdigest()
        assert (report["mode"], report["counts"]) == (mode, counts)
        if mode == "live_capture":
            pages = json.loads((data / f"receipts-2026-12-01-{cohort}.json").read_text())
            assert {p["run"] for p in pages} == {r["snapshot_run_id"] for r in report["results"]}
            assert all(p["complete"] and p["requests"] == 2 for p in pages)
