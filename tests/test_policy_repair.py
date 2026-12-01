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


def test_passive_training_corpus_restriction_requires_an_ai_object() -> None:
    text = (
        "Our articles may not be included in a training corpus for an LLM except with "
        "written consent."
    )

    assert plain_text_policy_rules(text) == {("ai", "qualified_restriction")}


def test_strict_prohibition_accepts_ai_evaluation_and_benchmarking() -> None:
    text = (
        "You are strictly prohibited from using our content to develop, train, evaluate, "
        "benchmark, or operate artificial intelligence systems."
    )

    assert plain_text_policy_rules(text) == {("ai", "prohibition")}


def test_explanatory_sentence_keeps_permission_with_both_activities() -> None:
    text = (
        "The publisher does not allow the use of its content to train artificial intelligence "
        "models. This means you can't use automated tools to scrape data and content from the "
        "site without written permission."
    )

    assert plain_text_policy_rules(text) == {
        ("ai", "qualified_restriction"),
        ("scraping", "qualified_restriction"),
    }


def test_agreement_lead_in_governs_negative_plain_text_items() -> None:
    text = """You agree:
not to send unsolicited messages;
not to conduct automated data collection, including scraping, on the website without consent;
not to impersonate another user.
"""

    assert plain_text_policy_rules(text) == {("scraping", "qualified_restriction")}


def test_ai_tool_clause_covers_training_on_publisher_content() -> None:
    text = (
        "You may not enable generative artificial intelligence tools to scrape, train on, or "
        "use any content from the services unless you have express written consent."
    )

    assert plain_text_policy_rules(text) == {
        ("ai", "qualified_restriction"),
        ("scraping", "qualified_restriction"),
    }


def test_conditional_crawler_grant_is_a_qualified_limit() -> None:
    text = "You may only use a crawler to crawl this website as permitted by its robots file."

    assert plain_text_policy_rules(text) == {("scraping", "qualified_restriction")}


def test_following_search_exception_qualifies_preceding_automation_rule() -> None:
    text = (
        "You agree not to use robots to scrape our website. Notwithstanding the foregoing, "
        "we grant public search engines permission to index public pages."
    )

    assert plain_text_policy_rules(text) == {("scraping", "qualified_restriction")}


def test_prior_panel_v1_receipt_retains_its_locked_rules() -> None:
    labels = (ROOT / "validation/full-policy-panel.json").read_bytes()
    report = json.loads(
        (ROOT / "validation/results-2026-12-01-policy-repair.json").read_text()
    )
    assert report["live_requests"] == 0
    assert report["labels_sha256"] == hashlib.sha256(labels).hexdigest()
    assert report["implementation_sha256"] == {
        "policy_signals.py": "f538725ff9fdfcd3b43a9157af8367cc1554e1297834c5cb9dfa771dbed194a9",
        "policy_clauses.py": "2f1b03516191fc0e535633b9d945627993b3424f01d50a92d3e8f240af54b611",
    }
    assert report["same_as_frozen_implementation"] is False
    for field in ("scraping", "ai"):
        scored = sum(report["summary"][split][field]["scored"] for split in report["summary"])
        supported = sum(
            report["summary"][split][field]["span_supported_matches"]
            for split in report["summary"]
        )
        assert (supported, scored) == (11, 11)
