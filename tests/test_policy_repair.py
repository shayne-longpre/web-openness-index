import hashlib
import json
from pathlib import Path

import pytest

from web_openness.probes.policy_clauses import plain_text_policy_rules

ROOT = Path(__file__).resolve().parents[1]


def test_plain_text_list_carries_actor_and_local_exception_to_items() -> None:
    text = """Absent prior written consent, you may not:
Copy or sell our content;
Use our articles to train large language models;
Use robots to scrape data from the service.
"""

    assert plain_text_policy_rules(text) == {
        ("ai", "qualified_restriction"),
        ("scraping", "qualified_restriction"),
    }


def test_passive_clause_resolves_material_activity_and_exception() -> None:
    text = (
        "Access to or extraction of our content for AI training and web scraping is "
        "prohibited, except as expressly licensed in writing."
    )

    assert plain_text_policy_rules(text) == {
        ("ai", "qualified_restriction"),
        ("scraping", "qualified_restriction"),
    }


@pytest.mark.parametrize(
    "text",
    [
        "We use our articles to train an artificial intelligence model when readers opt in.",
        "You grant us permission to use your submission to train our AI systems.",
        "Our editors may not use site content to train an AI model before publication.",
        "You may not use our content to train employees or develop a statistical model.",
        "Our policy discusses scraping, crawlers, automated tools, and data mining.",
        "You may not copy our content except for training artificial intelligence models.",
    ],
)
def test_plain_text_rules_abstain_without_a_visitor_activity_restriction(text: str) -> None:
    assert plain_text_policy_rules(text) == set()


def test_publisher_role_as_material_author_is_not_mistaken_for_the_actor() -> None:
    text = "You may not use our editors' articles to train artificial intelligence models."

    assert plain_text_policy_rules(text) == {("ai", "prohibition")}


def test_qualifier_in_another_clause_does_not_change_scraping_rule() -> None:
    text = (
        "Without written permission, you may not commercially syndicate our articles. "
        "You may not scrape this website."
    )

    assert plain_text_policy_rules(text) == {("scraping", "prohibition")}


@pytest.mark.parametrize(
    "text",
    [
        "You may scrape our articles for research, but you must not sell your account.",
        (
            "You may use our content to train AI models, but you must not disclose "
            "account passwords."
        ),
    ],
)
def test_unrelated_prohibition_does_not_reverse_an_explicit_grant(text: str) -> None:
    assert plain_text_policy_rules(text) == set()


def test_plain_text_list_stops_at_new_heading_before_permitted_use() -> None:
    text = """You may not:
Sell or transfer your account;
Permitted Uses
Use our content to train artificial intelligence models.
"""

    assert plain_text_policy_rules(text) == set()


def test_prior_panel_repair_receipt_is_bound_to_locked_rules() -> None:
    labels = (ROOT / "validation/full-policy-panel.json").read_bytes()
    report = json.loads(
        (ROOT / "validation/results-2026-12-01-policy-repair.json").read_text()
    )
    rules = ROOT / "src/web_openness/probes"

    assert report["live_requests"] == 0
    assert report["labels_sha256"] == hashlib.sha256(labels).hexdigest()
    assert report["implementation_sha256"] == {
        name: hashlib.sha256((rules / name).read_bytes()).hexdigest()
        for name in ("policy_signals.py", "policy_clauses.py")
    }
    assert report["same_as_frozen_implementation"] is False
    for field in ("scraping", "ai"):
        scored = sum(report["summary"][split][field]["scored"] for split in report["summary"])
        supported = sum(
            report["summary"][split][field]["span_supported_matches"]
            for split in report["summary"]
        )
        assert (supported, scored) == (11, 11)
