"""Direction matters: a conditional matcher hit mustn't pass an unconditional label."""

import json
import sys
from pathlib import Path
from zipfile import ZipFile

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import replay_policy_transfer as transfer


def test_first_blind_transfer_receipt_preserves_compared_and_unscored_outcomes() -> None:
    data = transfer.ROOT / "validation"
    key = data / "policy-transfer-primary.json"
    receipt = data / "results-2026-12-01-policy-transfer-primary.json"
    assert transfer.fresh.sha(key) == transfer.fresh.COHORT_SHA256["transfer-primary"]
    assert transfer.fresh.sha(receipt) == (
        "e9c1cab933e6fba65c5bfb58436231970ec86819b1b7aec6ffcddfbbfbcf1e11"
    )
    r = json.loads(receipt.read_bytes())
    assert r["labels_sha256"] == transfer.fresh.sha(key) and not r["live_requests"]
    assert r["same_as_explicit_code_lock"]
    for field, scored, correct in (("scraping", 11, 7), ("ai", 10, 6)):
        rows = [c["fields"][field] for c in r["cases"]]
        counts = r["summary"]["transfer-primary"][field]
        assert (counts["scored"], counts["span_supported_matches"]) == (scored, correct)
        assert sum(o["span_supported_match"] is True for o in rows) == correct
        assert sum(o["span_supported_match"] is None for o in rows) == 12 - scored
    agreement = [x["presence_agreement"] for x in r["second_reading"]["rows"]]
    assert agreement.count(True) == 5 and agreement.count(None) == 1


@pytest.mark.asyncio
async def test_unwarranted_qualification_changes_displayed_primary_metric(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Synthetic inputs only. No released publisher source or code-specific prediction.
    cohort = "transfer-reserve"
    panel = tmp_path / "panel.json"
    panel.write_text("{}")
    raw = {
        "expected": "restriction",
        "outcome": "observed",
        "result": "span_supported_positive",
        "rules": [{"id": "r", "qualified": True}],
        "supported_rules": ["r"],
        "span_supported_match": True,
        "whole_document_match": True,
    }
    key = {
        "cohort": cohort,
        "cases": [
            {
                "id": "unit.example",
                "url": "https://unit.example/terms",
                "scraping": ["restriction", [[1, 1]]],
            }
        ],
    }
    (tmp_path / "validation").mkdir()
    (tmp_path / "validation/policy-transfer-commitments.json").write_text(
        json.dumps({"panels": {cohort: {"manifest_sha256": transfer.fresh.sha(panel)}}})
    )
    archive = tmp_path / "archive.zip"
    with ZipFile(archive, "x") as bundle:
        bundle.writestr("tos/unit.example.txt", "You must not scrape.")
    monkeypatch.setattr(transfer, "ROOT", tmp_path)
    monkeypatch.setattr(transfer.fresh, "confirm_lock", lambda *_: key)

    async def fake_run(*_: object) -> dict:
        return {
            "cohort": cohort,
            "mode": "synthetic",
            "live_requests": 0,
            "labels_sha256": "",
            "implementation_sha256": {},
            "same_as_explicit_code_lock": True,
            "archive_sha256": "",
            "summary": {
                cohort: {
                    "scraping": {
                        "scored": 1,
                        "span_supported_matches": 1,
                        "whole_document_matches": 1,
                    }
                }
            },
            "measurement_harness": {},
            "supplemental_grants_not_in_denominators": [
                {"result": {"result": "grant_not_misread_as_restriction"}} for _ in range(2)
            ],
            "cases": [{"id": "unit.example", "fields": {"scraping": raw}}],
        }

    async def fake_span(*_: object) -> dict:
        return {"scraping": {"rules": [{"id": "r", "qualified": True}]}}

    monkeypatch.setattr(transfer.fresh, "evaluate", fake_run)
    monkeypatch.setattr(transfer.fresh.baseline, "read_policy", fake_span)
    result = await transfer.score(archive, panel, {}, tmp_path / "not-needed")
    row = result["cases"][0]["fields"]["scraping"]
    assert row["outcome"] == "observed" and row["result"] == "unexpected_qualification"
    assert not row["span_supported_match"] and row["raw_span_supported_match"]
    score = result["summary"][cohort]["scraping"]
    assert score["span_supported_matches"] == score["whole_document_matches"] == 0
    assert score["raw_span_supported_matches"] == score["raw_whole_document_matches"] == 1
