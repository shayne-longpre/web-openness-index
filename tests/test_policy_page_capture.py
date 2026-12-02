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


@pytest.mark.parametrize("profile", ["policy_page", "selected_page"])
async def test_policy_page_profile_does_not_follow_other_terms(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, profile: str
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
        [{"id": "one", "url": "https://example.org/article-policy/"}], dest, **{profile: True}
    )
    case = json.loads((dest / "capture.json").read_text())["cases"][0]
    assert "failure" not in case, case.get("failure")
    snapshot = json.loads(Path(case["snapshot"]).read_text())["observations"]
    assert paths == ["/robots.txt", "/article-policy/"]
    assert snapshot["legal.scraping_restrictions"]["outcome"] == "skipped"
    if profile == "policy_page":
        replay = importlib.import_module("replay_validation")
        labels = tmp_path / "labels.json"
        labels.write_text('{"labels":[{"case":"one","signal":"legal.scraping_restrictions"}]}')
        out = tmp_path / "selected"
        await replay.replay([dest / "capture.json"], labels, out, policy_page_only=True)
        result = json.loads((out / "capture.json").read_text())
        assert result["mode"] == "offline_selected_policy_page" and result["live_requests"] == 0
        observation = json.loads(Path(result["cases"][0]["snapshot"]).read_text())["observations"]
        assert observation["legal.scraping_restrictions"]["outcome"] == "no_evidence"
        assert paths == ["/robots.txt", "/article-policy/"]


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


def test_final_live_confirmation_does_not_credit_an_unfetched_restriction() -> None:
    data = Path(__file__).resolve().parents[1] / "validation"
    suffix = "2026-12-01-policy-scope-html.json"
    result = json.loads((data / f"results-{suffix}").read_text())
    receipts = {r["case"]: r for r in json.loads((data / f"receipts-{suffix}").read_text())}
    assert (
        result["labels_sha256"]
        == hashlib.sha256((data / f"labels-{suffix}").read_bytes()).hexdigest()
    )
    assert result["mode"] == "live_capture" and result["counts"] == {"match": 2, "unavailable": 2}
    for row in result["results"]:
        capture = receipts[row["case"]]
        assert row["snapshot_run_id"] == capture["run"]
        if row["case"] == "scope-html-grant":
            assert capture["complete"] and capture["requests"] == 2
            assert row["actual_outcome"] == "no_evidence" and row["result"] == "match"
        else:
            assert (
                not capture["complete"] and capture["requests"] == 1 and capture["status"] is None
            )
            assert row["actual_outcome"] == "skipped" and row["result"] == "unavailable"


def test_permission_first_reports_distinguish_a_missed_clause_from_robots_denial() -> None:
    data = Path(__file__).resolve().parents[1] / "validation"
    receipts = {
        r["case"]: r
        for r in json.loads((data / "receipts-permission-first-live.json").read_bytes())
    }
    known = json.loads((data / "results-permission-first-known-witnesses.json").read_bytes())
    assert len(known["results"]) == 4
    for row in known["results"]:
        witness = row["policy_witness"]
        assert witness["qualified"] and (
            witness.get("sentence_sha256") or witness.get("passage_sha256")
        )
        assert row["policy_witness_matched"] and row["result"] == "match"
    selected = json.loads((data / "results-permission-first-selected.json").read_bytes())
    live = json.loads((data / "results-permission-first-live.json").read_bytes())
    assert selected["mode"] == "offline_selected_policy_page" and live["mode"] == "live_capture"
    labels = (data / "labels-permission-first-html.json").read_bytes()
    assert live["labels_sha256"] == selected["labels_sha256"] == hashlib.sha256(labels).hexdigest()
    for row in selected["results"]:
        fetched = receipts[row["case"]]["complete"]
        assert receipts[row["case"]]["requests"] == (2 if fetched else 1)
        assert row["result"] == ("mismatch" if fetched else "unavailable")
        assert row["actual_outcome"] == ("no_evidence" if fetched else "skipped")
