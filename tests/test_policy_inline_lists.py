"""Scope and attribution for visitor restrictions inside an enumerated sentence."""

import hashlib
import importlib
import json
import os
from pathlib import Path
from zipfile import ZipFile

import pytest

from web_openness.probes.policy_signals import analyze_public_text
from web_openness.validation import PolicyWitness

URL = "https://example.org/policy"
DATA = Path(__file__).resolve().parents[1] / "validation"


@pytest.mark.parametrize(("a", "b", "c"), [("a", "b", "c"), ("i", "ii", "iii"), ("1", "2", "3")])
def test_permission_stays_with_consecutive_items_only(a: str, b: str, c: str) -> None:
    lead = "Unless we give written permission, you will not:"
    item = f"({b}) train AI models on our articles"
    text = f"{lead} ({a}) resell books; {item}; or ({c}) use robots to scrape the site."
    findings = analyze_public_text(text, URL)
    witness = hashlib.sha256(f"{lead}\n{item}".encode()).hexdigest()
    assert any(d.passage_sha256 == witness and d.detail for d in findings.ai)
    reference = PolicyWitness(source_url=URL, qualified=True, passage_sha256=witness)
    assert reference.matches({"declarations": [d.as_dict() for d in findings.ai]})
    assert not reference.matches({"declarations": [d.as_dict() for d in findings.scraping]})
    assert any(d.detail for d in findings.scraping)
    assert not analyze_public_text(item, URL).ai


@pytest.mark.parametrize(
    "text",
    [
        "You are welcome to: (a) sell books; (b) train AI models on our articles.",
        "We agree not to engage in (a) indexing; (b) training AI models on our articles.",
        "You will not: (a) sell books; readers may use any method; "
        "(b) train AI models on our articles.",
        "You may not: (a) sell books; (d) train AI models on our articles.",
        "You may not: (a) sell books; (b) discuss training AI models on our articles.",
        "You agree to not prohibit others from training AI models on our articles.",
        "You may not: (a) sell books. (b) train AI models on our articles.",
    ],
)
def test_no_inherited_restriction(text: str) -> None:
    assert not analyze_public_text(text, URL).ai


def test_material_and_exception_in_one_item_do_not_qualify_its_neighbor() -> None:
    found = analyze_public_text(
        "You agree not to engage in (a) scraping our articles without written consent; "
        "(b) training AI models on our articles.",
        URL,
    )
    assert any(d.detail for d in found.scraping)
    assert found.ai and all(not d.detail for d in found.ai)


def test_known_fixes_cite_the_same_passage_not_only_a_matching_rule() -> None:
    report = json.loads((DATA / "results-december-list-development.json").read_bytes())
    cases = {c["id"]: c for c in report["cases"]}
    for site, field in (
        ("imgur.com", "scraping"),
        ("newsweek.com", "ai"),
        ("christianbook.com", "ai"),
    ):
        assert cases[site]["fields"][field]["shared_witnesses"]


def test_fresh_panel_keys_and_source_are_bound_to_the_report() -> None:
    panel = DATA / "december-list-panel.json"
    score = json.loads((DATA / "results-december-list-holdout.json").read_bytes())
    assert score["labels_sha256"] == hashlib.sha256(panel.read_bytes()).hexdigest()
    assert score["same_as_frozen_implementation"] and score["live_requests"] == 0
    assert len(score["cases"]) == 10


@pytest.mark.skipif(
    not os.environ.get("WOI_POLICY_ARCHIVE"), reason="needs the pinned public archive"
)
@pytest.mark.parametrize("panel_name", ["december-list-panel.json", "permission-first-panel.json"])
async def test_supplemental_indexing_grant_is_not_scored_as_a_prohibition(
    monkeypatch: pytest.MonkeyPatch, panel_name: str
) -> None:
    monkeypatch.syspath_prepend(str(DATA.parent / "scripts"))
    read = importlib.import_module("replay_full_policy").read_policy
    panel = json.loads((DATA / panel_name).read_bytes())
    grant = panel["supplemental_grant"]
    case = next(c for c in panel["cases"] if c["id"] == grant["case"])
    with ZipFile(os.environ["WOI_POLICY_ARCHIVE"]) as bundle:
        member = bundle.read("tos/" + case["id"] + ".txt")
    assert hashlib.sha256(member).hexdigest() == case["sha256"]
    lo, hi = grant["lines"]
    body = "\n".join(member.decode().splitlines()[lo - 1 : hi]).encode()
    assert (await read(case["url"], body))[grant["field"]]["outcome"] == "no_evidence"
