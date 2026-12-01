"""Scope and attribution for visitor restrictions inside an enumerated sentence."""

import hashlib

import pytest

from web_openness.probes.policy_signals import analyze_public_text

URL = "https://example.org/policy"


@pytest.mark.parametrize(("a", "b", "c"), [("a", "b", "c"), ("i", "ii", "iii"), ("1", "2", "3")])
def test_permission_stays_with_consecutive_items_only(a: str, b: str, c: str) -> None:
    lead = "Unless we give written permission, you will not:"
    item = f"({b}) train AI models on our articles"
    text = f"{lead} ({a}) resell books; {item}; or ({c}) use robots to scrape the site."
    findings = analyze_public_text(text, URL)
    witness = hashlib.sha256(f"{lead}\n{item}".encode()).hexdigest()
    assert any(d.passage_sha256 == witness and d.detail for d in findings.ai)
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
