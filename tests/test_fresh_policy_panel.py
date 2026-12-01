"""The holdout machinery must reject changed sources/reader selections before scoring."""

import importlib
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
fresh = importlib.import_module("replay_fresh_policy")


def test_archived_v1_receipt_and_blind_review_are_immutable() -> None:
    data = fresh.ROOT / "validation"
    key = data / "fresh-policy-panel.json"
    saved = data / "results-2026-12-01-fresh-policy-panel.json"
    assert fresh.sha(key) == fresh.COHORT_SHA256["primary"]
    assert fresh.sha(saved) == "0559ec6233edc3d326e4a67bdac466ade640624a12efed2259d0b350c660c49d"
    report = json.loads(saved.read_bytes())
    assert report["same_as_explicit_code_lock"] and not report["live_requests"]
    assert report["labels_sha256"] == fresh.sha(key)
    assert len({c["id"] for c in report["cases"]}) == 14
    for field in ("scraping", "ai"):
        summary = report["summary"]["holdout"][field]
        assert (summary["scored"], summary["span_supported_matches"]) == (13, 8)
    review = fresh.compare_second_reading(
        json.loads(key.read_bytes()), json.loads((data / "policy-second-reading.json").read_bytes())
    )
    assert review["rows"] == report["second_reading"]["rows"]
    assert len(review["rows"]) == 8
    assert all(row["presence_agreement"] for row in review["rows"])
    assert {r["result"]["result"] for r in report["supplemental_grants_not_in_denominators"]} == {
        "grant_not_misread_as_restriction"
    }


def test_tampered_labels_fail_before_scoring(tmp_path: Path) -> None:
    target = tmp_path / "changed.json"
    target.write_text(json.dumps({"cohort": "primary", "cases": []}))
    with pytest.raises(ValueError, match="frozen labels mismatch"):
        fresh.confirm_lock(target, {})


def test_final_reserve_remains_disjoint_and_reports_lost_qualification() -> None:
    data = fresh.ROOT / "validation"
    reserve = data / "reserve-policy-panel.json"
    result = data / "results-2026-12-01-reserve-policy-panel.json"
    assert fresh.sha(reserve) == fresh.COHORT_SHA256["reserve"]
    assert fresh.sha(result) == "75ce9946e4febe8018fba48a81b17951e2ff11373a4721258f0c44e5e3979432"
    key = json.loads(reserve.read_bytes())
    primary = json.loads((data / "fresh-policy-panel.json").read_bytes())
    assert primary["freeze_utc"] == key["freeze_utc"]
    for attr in ("id", "operator", "sha256"):
        identifiers = {c[attr] for c in key["cases"]}
        assert len(identifiers) == 6 and identifiers.isdisjoint(c[attr] for c in primary["cases"])
    report = json.loads(result.read_bytes())
    assert report["same_as_explicit_code_lock"] and not report["live_requests"]
    assert report["labels_sha256"] == fresh.sha(reserve)
    summary = report["summary"]["reserve"]
    assert summary["scraping"]["span_supported_matches"] == summary["scraping"]["scored"] == 6
    assert summary["ai"]["span_supported_matches"] == 5 and summary["ai"]["scored"] == 6
    failed = [r for r in report["cases"] if not r["fields"]["ai"]["span_supported_match"]]
    assert len(failed) == 1 and failed[0]["fields"]["ai"]["result"] == "qualification_missed"
    assert {s["result"]["result"] for s in report["supplemental_grants_not_in_denominators"]} == {
        "grant_not_misread_as_restriction"
    }


def test_secondary_reader_comparison_preserves_scope_and_disagreement() -> None:
    case = {
        "id": "example.org",
        "sha256": "a",
        "scraping": ["qualified", [[1, 3]]],
        "ai": ["different_actor", [[4, 4]]],
    }
    manifest = {"cases": [case], "protocol": {"second_reader_ids": ["example.org"]}}
    row = {
        "member": "tos/example.org.txt",
        "source_sha256": "a",
        "scraping": {"classification": "explicit_restriction", "evidence_lines": [5]},
        "ai": {"classification": "explicit_restriction", "evidence_lines": [4]},
    }
    result = fresh.compare_second_reading(manifest, {"documents": [row]})["rows"]
    assert result[0]["presence_agreement"] and not result[0]["positive_line_overlap"]
    assert not result[1]["presence_agreement"] and result[1]["positive_line_overlap"] is None
    with pytest.raises(ValueError, match="exactly"):
        fresh.compare_second_reading(manifest, {"documents": [row, row]})
    row["source_sha256"] = "b"
    with pytest.raises(ValueError, match="different source"):
        fresh.compare_second_reading(manifest, {"documents": [row]})


def test_final_stopping_panel_keeps_every_unscored_judgment_and_miss() -> None:
    data = fresh.ROOT / "validation"
    manifest = data / "final-policy-panel.json"
    saved = data / "results-2026-12-01-final-policy-panel.json"
    assert fresh.sha(manifest) == fresh.COHORT_SHA256["final"]
    assert fresh.sha(saved) == "68c4d91faddc412212df8c779451c158e236d505451bfa08a2fe596e45b761b1"
    cases = json.loads(manifest.read_bytes())["cases"]
    for filename in (
        "full-policy-panel.json",
        "fresh-policy-panel.json",
        "reserve-policy-panel.json",
    ):
        previous = json.loads((data / filename).read_bytes())["cases"]
        for attr in ("id", "sha256", "operator"):
            assert {c[attr] for c in cases}.isdisjoint(c[attr] for c in previous)
    result = json.loads(saved.read_bytes())
    assert result["same_as_explicit_code_lock"] and result["live_requests"] == 0
    assert result["labels_sha256"] == fresh.sha(manifest)
    for field, comparable, matched, missing in (("scraping", 10, 9, 2), ("ai", 11, 10, 1)):
        score = result["summary"]["final"][field]
        assert (score["docs"], score["scored"], score["span_supported_matches"]) == (
            12,
            comparable,
            matched,
        )
        assert score["outcomes"]["unscored"] == missing
        assert score["outcomes"]["restriction_missed"] == 1
        assert score["outcomes"].get("false_positive", 0) == 0
    assert {s["result"]["result"] for s in result["supplemental_grants_not_in_denominators"]} == {
        "grant_not_misread_as_restriction"
    }
