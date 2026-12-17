"""The public evidence contains labels/locators, not copies of complete publisher policies."""

import hashlib
import importlib.util
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location(
    "policy_replay", ROOT / "scripts/replay_full_policy.py"
)
assert spec and spec.loader
replay = importlib.util.module_from_spec(spec)
spec.loader.exec_module(replay)


def test_frozen_panel_integrity_and_source_separation() -> None:
    labels = (ROOT / "validation/full-policy-panel.json").read_bytes()
    report = json.loads((ROOT / "validation/results-2026-11-30-full-policy-panel.json").read_text())
    cases = json.loads(labels)["cases"]
    assert report["labels_sha256"] == hashlib.sha256(labels).hexdigest()
    assert report["same_as_frozen_implementation"] and report["live_requests"] == 0
    assert len({r["operator"] for r in cases}) == len({r["sha256"] for r in cases}) == 12
    assert len([r for r in cases if r["split"] == "holdout"]) == 10
    assert {r["id"] for r in cases} == {r["id"] for r in report["cases"]}
    assert report["summary"]["holdout"]["scraping"]["scored"] == 9
    assert report["summary"]["holdout"]["scraping"]["span_supported_matches"] == 5
    assert report["summary"]["holdout"]["ai"]["span_supported_matches"] == 5


@pytest.mark.parametrize("name,count", [("full-policy-panel", 12), ("permission-first-panel", 9)])
def test_blinded_forms_contain_no_predictions_or_preselected_spans(name: str, count: int) -> None:
    form = replay.blank_review_form(ROOT / "validation" / f"{name}.json")
    assert form.get("archive") or form["dataset"].startswith("https://")
    assert len(form["cases"]) == count
    for case in form["cases"]:
        assert set(case) == {"member", "sha256", "document_scope", "fields"}
        assert all(row["spans"] == [] and row["meaning"] is None for row in case["fields"].values())


def test_page_hit_must_also_reproduce_with_expected_qualifier_at_span() -> None:
    whole = {"outcome": "observed", "rules": [{"id": "r", "qualified": True}]}
    excerpt = {"outcome": "observed", "rules": [{"id": "r", "qualified": False}]}
    result = replay.comparison("qualified", whole, [excerpt])
    assert result["whole_document_match"] and not result["span_supported_match"]
    assert result["result"] == "document_positive_only"


async def test_policy_source_can_point_to_a_fragment_without_sending_it_over_http() -> None:
    body = b"You may not scrape our articles."
    url = "https://example.org/terms?version=1"
    assert await replay.read_policy(url + "#access", body) == await replay.read_policy(url, body)


@pytest.mark.asyncio
async def test_explicit_permission_and_unrelated_actor_do_not_become_general_license() -> None:
    # Synthetic grant (not a publisher comparison): project meanings stay distinct even
    # though neither field encodes an affirmative permission.
    data = (
        b"You may scrape our articles for noncommercial research. Authors must disclose AI editing."
    )
    actual = await replay.read_policy("https://example.org/terms", data)
    grant = replay.comparison("explicit_grant", actual["scraping"], [])
    assert grant["result"] == "grant_not_misread_as_restriction"
    assert grant["outcome"] == "no_evidence"
    assert replay.comparison("different_actor", actual["ai"], [])["expected"] == "different_actor"
    assert replay.comparison("incomparable", actual["ai"], [])["span_supported_match"] is None
