import hashlib
import json
from pathlib import Path

import httpx
import pytest

from web_openness.config import ScanConfig
from web_openness.pipeline import Scanner
from web_openness.probes import HomepageProbe, PolicySignalsProbe, RobotsProbe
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


def test_negative_anaphor_resolves_publisher_material_and_purpose() -> None:
    text = (
        "The articles, diagrams, and tutorials are original work. None of it may be copied, "
        "scraped, or stored to train or fine-tune an AI model."
    )

    assert plain_text_policy_rules(text) == {
        ("ai", "prohibition"),
        ("scraping", "prohibition"),
    }


@pytest.mark.parametrize(
    "text",
    [
        (
            "My articles and diagrams are original work. All of it may be copied and used to "
            "train AI models with attribution."
        ),
        (
            "Third-party submissions are displayed for readers. None of them may be copied or "
            "used to train an AI model."
        ),
        (
            "Your account data and private messages remain yours. None of it may be copied or "
            "used to train an AI model."
        ),
    ],
)
def test_anaphor_does_not_reverse_grants_or_attach_to_other_referents(text: str) -> None:
    assert plain_text_policy_rules(text) == set()


def test_machine_learning_hyphen_preserves_written_consent() -> None:
    text = (
        "You may not use our content to train, fine-tune, or evaluate machine-learning or AI "
        "systems without prior written consent."
    )

    assert plain_text_policy_rules(text) == {("ai", "qualified_restriction")}


def test_harmful_automated_download_condition_is_not_a_generic_load_rule() -> None:
    text = """You may not otherwise alter or use our content without prior written consent nor may
you undertake any activity such as computer programs that automatically download or export our
content and that may interfere with, disrupt or otherwise burden our servers.
"""

    assert plain_text_policy_rules(text) == {("scraping", "qualified_restriction")}
    assert (
        plain_text_policy_rules("Downloads may be rate-limited when server load is high.") == set()
    )
    assert (
        plain_text_policy_rules(
            "You may not interfere with, disrupt, or otherwise burden our servers."
        )
        == set()
    )


def test_third_party_ai_use_requires_rightsholder_authorization() -> None:
    text = (
        "Neither the service nor any third party is allowed to use, copy, or reproduce any "
        "content delivered under separate agreements and owned by third-party rights holders "
        "for the purposes of informing, training, developing (or as input to) artificial "
        "intelligence technologies without authorization from the applicable rightsholders."
    )

    assert plain_text_policy_rules(text) == {("ai", "qualified_restriction")}


@pytest.mark.parametrize(
    "text",
    [
        "We will not use your content to train AI models without your opt-in consent.",
        (
            "Third parties are allowed to use their own content to train AI models with "
            "rightsholder authorization."
        ),
        (
            "Neither the publisher nor any third party is allowed to sell user accounts "
            "without authorization."
        ),
    ],
)
def test_rightsholder_rule_does_not_reverse_actor_or_activity(text: str) -> None:
    assert plain_text_policy_rules(text) == set()


def test_passive_content_governor_applies_authorization_to_flattened_items() -> None:
    text = (
        "Unless expressly authorized in writing by the publisher, content published on our site "
        "may not be used for: training or fine-tuning artificial intelligence models; bulk "
        "scraping, extraction or automated collection of our content."
    )

    assert plain_text_policy_rules(text) == {
        ("ai", "qualified_restriction"),
        ("scraping", "qualified_restriction"),
    }
    assert (
        plain_text_policy_rules(
            "Unless authorized by the uploader, user content may not be used for: "
            "training AI models."
        )
        == set()
    )


@pytest.mark.parametrize(
    "text",
    [
        (
            "Our content may not be used for: developing harmful applications. "
            "Our handbook covers AI training."
        ),
        (
            "Our content may not be used for: developing harmful applications. "
            "Our staff write about scraping."
        ),
    ],
)
def test_flattened_governor_stops_before_an_unrelated_sentence(text: str) -> None:
    assert plain_text_policy_rules(text) == set()


def test_flattened_governor_does_not_borrow_a_second_activity() -> None:
    text = (
        "Our content may not be used for: training AI models. "
        "To learn about scraping, read the tutorial."
    )

    assert plain_text_policy_rules(text) == {("ai", "prohibition")}


def test_negative_publisher_content_subject_covers_both_activities() -> None:
    assert plain_text_policy_rules(
        "None of our content may be scraped or stored to train AI models."
    ) == {
        ("ai", "prohibition"),
        ("scraping", "prohibition"),
    }
    assert (
        plain_text_policy_rules(
            "None of your content may be scraped or stored to train our AI models."
        )
        == set()
    )


def test_negative_publisher_content_does_not_reverse_a_contrasting_grant() -> None:
    assert plain_text_policy_rules(
        "None of our content may be scraped, but you may use it to train AI models."
    ) == {("scraping", "prohibition")}


def test_but_not_limited_to_does_not_split_the_operating_clause() -> None:
    text = (
        "You may not enable AI tools to scrape or train on our content, including but not "
        "limited to our database, unless you have prior written consent."
    )

    assert plain_text_policy_rules(text) == {
        ("ai", "qualified_restriction"),
        ("scraping", "qualified_restriction"),
    }


def test_labeled_no_ai_content_is_a_scope_condition() -> None:
    text = (
        "You shall not collect, scrape, or otherwise use NoAI Content in datasets used by "
        "generative AI programs or in the development of generative AI programs."
    )

    assert plain_text_policy_rules(text) == {
        ("ai", "qualified_restriction"),
        ("scraping", "qualified_restriction"),
    }
    assert (
        plain_text_policy_rules("Creators may label their projects NoAI Content if they prefer.")
        == set()
    )


def test_approved_application_exception_survives_soft_wrapped_parentheses() -> None:
    text = """You shall not use automated means (
e.g.
scraping, robots,
etc.
) other than approved data applications to collect our content from the service.
"""

    assert plain_text_policy_rules(text) == {("scraping", "qualified_restriction")}
    assert (
        plain_text_policy_rules("You shall not use our content other than with approved scrapers.")
        == set()
    )


def test_malformed_bounded_exception_abstains() -> None:
    text = "Other than you may not use approved data applications to access our content."

    assert plain_text_policy_rules(text) == set()


def test_unacceptable_conduct_intro_governs_collection_item() -> None:
    text = (
        "We consider the following behavior unacceptable conduct and may terminate your account "
        "if you engage in the following activities:\n\n"
        "Using an automatic device or equivalent manual process to page-scrape and obtain our "
        "content through means not purposely made available by the site."
    )

    assert plain_text_policy_rules(text) == {("scraping", "qualified_restriction")}
    assert (
        plain_text_policy_rules(
            "Our handbook describes the following unacceptable behavior:\n"
            "Using robots to scrape another publisher's site."
        )
        == set()
    )


def test_written_consent_governs_scraping_and_model_items() -> None:
    text = (
        "Without prior written consent from us, you aren't allowed to:\n"
        "Visit our services for content scraping through manual, mechanical, or automated means.\n"
        "Use our content for data mining, or develop or train software and data models including "
        "generative artificial intelligence models."
    )

    assert plain_text_policy_rules(text) == {
        ("ai", "qualified_restriction"),
        ("scraping", "qualified_restriction"),
    }
    assert (
        plain_text_policy_rules(
            "With prior written consent, you are allowed to use our content to train AI models."
        )
        == set()
    )


def test_ai_purpose_and_action_series_remain_operative() -> None:
    assert plain_text_policy_rules(
        "You agree not to use our content for the training, development of, or improvement of "
        "any artificial intelligence model."
    ) == {("ai", "prohibition")}
    assert plain_text_policy_rules(
        "Except as authorized in writing, you agree not to scrape our content, including for "
        "purposes related to A.I. machine learning."
    ) == {
        ("ai", "qualified_restriction"),
        ("scraping", "qualified_restriction"),
    }
    assert (
        plain_text_policy_rules("Our handbook discusses purposes related to AI machine learning.")
        == set()
    )


def test_outer_prohibition_is_required_for_nested_collection_items() -> None:
    section = """You must not:

Use our site for the following without prior written permission:
collect, scrape, or otherwise use NoAI Content in datasets used by generative AI programs.
"""
    excerpt_without_governor = """Use our site for the following without prior written permission:
collect, scrape, or otherwise use NoAI Content in datasets used by generative AI programs.
"""

    assert plain_text_policy_rules(section) == {
        ("ai", "qualified_restriction"),
        ("scraping", "qualified_restriction"),
    }
    assert plain_text_policy_rules(excerpt_without_governor) == set()


@pytest.mark.asyncio
async def test_passive_content_governor_applies_to_html_list_items() -> None:
    origin = "https://example.org"
    target = origin + "/ai-policy/"

    def respond(request: httpx.Request) -> httpx.Response:
        if str(request.url) == origin + "/robots.txt":
            return httpx.Response(200, text="User-agent: *\nAllow: /")
        assert str(request.url) == target
        return httpx.Response(
            200,
            headers={"content-type": "text/html"},
            text=(
                "<h2>Model development</h2>"
                "<p>Unless expressly authorized in writing by the publisher, content published "
                "on our site may not be used for:</p>"
                "<ul><li>training or fine-tuning artificial intelligence models;</li>"
                "<li>bulk scraping, extraction or automated collection of our content;</li></ul>"
            ),
        )

    snapshot = await Scanner(
        ScanConfig(
            page_mode=True,
            request_budget=2,
            request_delay_seconds=0,
            transient_retry_limit=0,
            politeness_db_path=None,
        ),
        probes=(RobotsProbe(), HomepageProbe(), PolicySignalsProbe()),
        transport=httpx.MockTransport(respond),
    ).scan(target)

    for key in ("legal.scraping_restrictions", "legal.ai_restrictions"):
        result = snapshot.observations[key]
        assert result.outcome == "observed"
        assert result.value is not None
        assert all(item.get("detail") for item in result.value["declarations"])


@pytest.mark.asyncio
async def test_complete_policy_html_survives_unavailable_link_budget() -> None:
    # Newly authored HTML, not the private response or an additional live example.
    origin = "https://example.org"
    target = origin + "/policy/"
    requested: list[str] = []

    def respond(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        requested.append(url)
        if url == origin + "/robots.txt":
            return httpx.Response(200, text="User-agent: *\nAllow: /")
        assert url == target
        return httpx.Response(
            200,
            headers={"content-type": "text/html"},
            text=(
                "<p>Search engines may index the site's reviews.</p>"
                "<p>Our articles may not be scraped or used to train an AI model.</p>"
                "<a href='/other-terms'>Terms of use</a>"
            ),
        )

    snapshot = await Scanner(
        ScanConfig(
            page_mode=True,
            request_budget=2,
            request_delay_seconds=0,
            transient_retry_limit=0,
            politeness_db_path=None,
        ),
        probes=(RobotsProbe(), HomepageProbe(), PolicySignalsProbe()),
        transport=httpx.MockTransport(respond),
    ).scan(target)

    assert requested == [origin + "/robots.txt", target]
    assert snapshot.observations["legal.scraping_restrictions"].outcome == "observed"
    assert snapshot.observations["legal.ai_restrictions"].outcome == "observed"


def test_prior_panel_v1_receipt_retains_its_locked_rules() -> None:
    labels = (ROOT / "validation/full-policy-panel.json").read_bytes()
    report = json.loads((ROOT / "validation/results-2026-12-01-policy-repair.json").read_text())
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
            report["summary"][split][field]["span_supported_matches"] for split in report["summary"]
        )
        assert (supported, scored) == (11, 11)


@pytest.mark.parametrize(
    ("report_name", "labels_name", "expected"),
    [
        ("results-2026-12-01-policy-repair-v2.json", "full-policy-panel.json", 11),
        ("results-2026-12-01-primary-repair-v2.json", "fresh-policy-panel.json", 13),
    ],
)
def test_v2_development_receipts_retain_locked_rules(
    report_name: str, labels_name: str, expected: int
) -> None:
    labels = (ROOT / "validation" / labels_name).read_bytes()
    report = json.loads((ROOT / "validation" / report_name).read_text())
    assert report["live_requests"] == 0
    assert report["labels_sha256"] == hashlib.sha256(labels).hexdigest()
    assert report["implementation_sha256"] == {
        "policy_signals.py": "f538725ff9fdfcd3b43a9157af8367cc1554e1297834c5cb9dfa771dbed194a9",
        "policy_clauses.py": "38a47b7e6b8d35ec5b1cc84f641e5390b9335c9c07ce85964e83f73a51a5073f",
    }
    for field in ("scraping", "ai"):
        scored = sum(split[field]["scored"] for split in report["summary"].values())
        supported = sum(
            split[field]["span_supported_matches"] for split in report["summary"].values()
        )
        assert (supported, scored) == (expected, expected)

    if report_name == "results-2026-12-01-primary-repair-v2.json":
        checks = report["supplemental_grants_not_in_denominators"]
        assert len(checks) == 2
        assert all(check["result"]["outcome"] == "no_evidence" for check in checks)


def test_v3_regression_receipt_retains_tested_rules_and_source_hashes() -> None:
    report = json.loads(
        (ROOT / "validation/results-2026-12-01-policy-regression-v3.json").read_text()
    )
    assert report["live_requests"] == 0
    assert report["implementation_sha256"] == {
        "policy_signals.py": "f538725ff9fdfcd3b43a9157af8367cc1554e1297834c5cb9dfa771dbed194a9",
        "policy_clauses.py": "da2788dd93324c4a3b98fa9acc9714392ce16ad8330c29c47363808480cefc6c",
    }
    for cohort, labels_name, expected in (
        ("original_panel", "full-policy-panel.json", 11),
        ("primary_panel", "fresh-policy-panel.json", 13),
        ("reserve_panel", "reserve-policy-panel.json", 6),
    ):
        result = report["cohorts"][cohort]
        labels = (ROOT / "validation" / labels_name).read_bytes()
        assert result["labels_sha256"] == hashlib.sha256(labels).hexdigest()
        for field in ("scraping", "ai"):
            assert result[field] == {
                "scored": expected,
                "span_supported_matches": expected,
            }

    historical = report["historical_secondary"]
    labels = (ROOT / historical["labels"]).read_bytes()
    assert historical["labels_sha256"] == hashlib.sha256(labels).hexdigest()
    assert (historical["matches"], historical["comparable"]) == (7, 7)

    html = report["disclosed_html_pair"]
    labels = (ROOT / html["labels"]).read_bytes()
    assert html["labels_sha256"] == hashlib.sha256(labels).hexdigest()
    pages = json.loads((ROOT / "validation/receipts-2026-12-01-policy-html-pair.json").read_text())
    replay = json.loads(
        (ROOT / "validation/results-2026-12-01-policy-html-v3-replay.json").read_text()
    )
    for page in pages:
        result = html[page["case"].replace("-", "_")]
        assert result["requests"] == page["requests"] == 2
        comparisons = [r for r in replay["results"] if r["case"] == page["case"]]
        assert {r["signal"] for r in comparisons} == {
            "legal.scraping_restrictions",
            "legal.ai_restrictions",
        }
        for row in comparisons:
            field = "scraping" if "scraping" in row["signal"] else "ai"
            assert row["result"] == "match"
            assert result[field] == (
                "correct_abstention" if row["actual_outcome"] == "no_evidence" else "match"
            )


def test_v4_repair_receipt_pins_disclosed_sources_and_opened_regressions() -> None:
    report = json.loads((ROOT / "validation/results-2026-12-01-policy-repair-v4.json").read_text())
    assert report["live_requests"] == 0
    assert report["implementation_sha256"] == {
        "policy_signals.py": "f538725ff9fdfcd3b43a9157af8367cc1554e1297834c5cb9dfa771dbed194a9",
        "policy_clauses.py": "f48685550e0dab59f69cdbd0d7f6b6813540dba41a947f696f8f22f62491c785",
    }
    for cohort in report["opened_regressions"].values():
        labels = (ROOT / cohort["labels"]).read_bytes()
        assert cohort["labels_sha256"] == hashlib.sha256(labels).hexdigest()

    html = report["disclosed_repairs"]["governed_html_authorization"]
    labels = (ROOT / html["labels"]).read_bytes()
    assert html["labels_sha256"] == hashlib.sha256(labels).hexdigest()
    assert html["offline_replay_matches"] == 2


def test_v5_repair_receipt_pins_opened_primary_and_v4_receipt() -> None:
    report = json.loads((ROOT / "validation/results-2026-12-01-policy-repair-v5.json").read_text())
    assert report["live_requests"] == 0
    assert report["implementation_sha256"] == {
        "policy_signals.py": "f538725ff9fdfcd3b43a9157af8367cc1554e1297834c5cb9dfa771dbed194a9",
        "policy_clauses.py": "6349ac583f148381d8ace60a2f1f64d57ac3e34cb72a106d1cb361a3464bc8ab",
    }
    primary = report["opened_primary"]
    assert (
        primary["labels_sha256"]
        == hashlib.sha256((ROOT / primary["labels"]).read_bytes()).hexdigest()
    )
    assert (
        primary["immutable_v4_result_sha256"]
        == hashlib.sha256(
            (ROOT / "validation/results-2026-12-01-policy-transfer-primary.json").read_bytes()
        ).hexdigest()
    )
    prior = report["earlier_disclosed_repairs"]
    assert (
        prior["v4_receipt_sha256"]
        == hashlib.sha256((ROOT / prior["v4_receipt"]).read_bytes()).hexdigest()
    )
    assert primary["scraping"] == {
        "scored": 11,
        "whole_document_matches": 11,
        "span_supported_matches": 10,
    }
    assert primary["ai"] == {
        "scored": 10,
        "whole_document_matches": 10,
        "span_supported_matches": 10,
    }
