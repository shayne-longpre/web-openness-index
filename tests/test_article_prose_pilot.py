"""Audit the pilot without revisiting any publication or reading private inputs."""

import hashlib
import json
import runpy
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[1]
ARTIFACTS = ROOT / "validation"
DESIGN = ARTIFACTS / "labels-2026-11-30-article-prose.json"


def saved(prefix: str) -> dict[str, Any]:
    record = json.loads((ARTIFACTS / f"{prefix}-2026-11-30-article-prose.json").read_text())
    assert isinstance(record, dict)
    return record


def test_live_disagreement_and_offline_positive_remain_distinct() -> None:
    design = json.loads(DESIGN.read_text())
    live, diagnostic, report = (saved(x) for x in ("receipts", "diagnostic", "results"))
    assert hashlib.sha256(DESIGN.read_bytes()).hexdigest() == live["labels_sha256"]
    assert live["labels_sha256"] == report["labels_sha256"]
    assert report["mode"] == live["mode"] == "live_capture"
    assert diagnostic["mode"] == "offline_pinned_source_diagnostic"
    assert report["counts"] == {"mismatch": 1}
    assert report["results"][0]["snapshot_run_id"] == live["run_id"]
    assert live["direct"]["fingerprint"] == live["browser"]["fingerprint"]
    assert live["browser"]["document_char_delta"] != 0
    assert live["browser"]["article_paragraphs_changed"] is False
    assert set(live["browser"]["authorized_paths"]) == set(
        design["protocol"]["browser_same_origin_paths"]
    )
    assert live["browser"]["requests"] <= design["protocol"]["browser_max_requests"] <= 10
    assert live["browser"]["third_party_requests"] == live["interactions"] == live["retries"] == 0
    assert live["browser"]["transferred_response_bytes"] < design["protocol"]["browser_total_bytes"]

    blocked, pending = diagnostic["conditions"]
    assert blocked["banner"] == "blocked" and pending["banner"] == "pending"
    assert blocked["fingerprint"] == live["browser"]["fingerprint"] != pending["fingerprint"]
    assert blocked["passages"] == live["direct"]["passages"] == live["browser"]["passages"]
    assert any("drawImage" in error for error in blocked["page_errors"])
    assert not pending["page_errors"]
    assert pending["passages"] == {p["id"]: p["browser"] for p in design["passages"]}
    assert pending["facts"]["bannerNaturalWidth"] == blocked["facts"]["bannerNaturalWidth"] == 0
    assert pending["fulfilled_source_bytes"] == blocked["fulfilled_source_bytes"]


@pytest.mark.parametrize(
    ("count", "browser", "cap"),
    [(1, False, 5), (2, True, 5), (1, True, 3), (1, True, 11)],
)
async def test_invalid_capture_budget_refused_before_any_capture(
    tmp_path: Path, count: int, browser: bool, cap: int
) -> None:
    capture = runpy.run_path(str(ROOT / "scripts/capture_validation.py"))["capture"]
    output = tmp_path / "must-not-exist"
    with pytest.raises(ValueError):
        await capture([{}] * count, output, browser_pair=browser, browser_max_requests=cap)
    assert not output.exists()
