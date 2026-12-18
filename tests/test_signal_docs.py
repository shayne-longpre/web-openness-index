import hashlib
import json
import re
from pathlib import Path

import pytest

from web_openness.signals import SIGNAL_KEYS

ROOT = Path(__file__).resolve().parents[1]
READY_REPORTS = {
    "specs": {"agent.openapi"},
    "login": {"human.login_required"},
    "purposes": {"crawler.bot_categories"},
    "licenses": {"legal.license"},
    "core": {
        "human.homepage_status",
        "human.homepage_content_type",
        "metadata.canonical_url",
        "metadata.open_graph",
    },
    "discovery": {
        "crawler.robots_status",
        "crawler.user_agents",
        "crawler.sitemaps",
        "crawler.declared_path_policies",
        "metadata.sitemap_exists",
        "metadata.sitemap_status",
        "metadata.sitemap_document_type",
        "metadata.sitemap_url_count",
        "metadata.sitemap_child_sitemap_count",
    },
    "language": {"metadata.html_language"},
    "html": {
        "metadata.generator",
        "metadata.json_ld",
        "metadata.web_manifest_url",
        "metadata.opensearch_url",
    },
    "dns": {"network.dns_canonical_name"},
    "feeds": {"metadata.feeds"},
    "ai-root": {"crawler.ai_homepage_policies"},
    "disposition": {"human.http_access_disposition", "human.authentication_challenge"},
    "rules": {
        "crawler.robots_exists",
        "crawler.homepage_policy_allowed",
        "crawler.ai_specific_user_agents",
        "crawler.crawl_delays",
    },
    "access": {
        "crawler.http_status_distribution",
        "crawler.http_403_frequency",
        "crawler.http_429_frequency",
        "human.rate_limited",
    },
    "responses": {
        "infrastructure.server_header",
        "infrastructure.security_headers",
        "infrastructure.cache_headers",
        "infrastructure.cache_status",
        "infrastructure.edge_location_hints",
        "infrastructure.http3_advertised",
        "infrastructure.content_encoding",
    },
}


def test_signal_table_covers_registry_exactly_once() -> None:
    path = Path(__file__).resolve().parents[1] / "docs" / "signals.md"
    rows = re.findall(r"^\| `([a-z_]+\.[a-z_0-9]+)` \|.*$", path.read_text(), re.MULTILINE)
    assert len(rows) == len(set(rows))
    assert set(rows) == set(SIGNAL_KEYS)


def test_ready_labels_have_scopes_and_varied_matching_evidence() -> None:
    table = (ROOT / "docs/signals.md").read_text()
    ready = set(re.findall(r"^\| `([^`]+)` \|.*\| Ready \|$", table, re.MULTILINE))
    # Several scopes use separate live and corrected comparisons, checked below.
    assert ready == set.union(
        *READY_REPORTS.values(),
        {
            "human.article_evidence",
            "agent.api_operations",
            "agent.access_declarations",
            "crawler.reuse_declarations",
            "crawler.browser_http_difference",
            "crawler.purpose_policies",
            "crawler.content_signals",
            "crawler.page_directives",
            "human.paywall_detected",
            "economic.subscription_required",
            "infrastructure.challenge_response",
            "infrastructure.bot_management_hints",
            "agent.tollbit_gateway",
            "infrastructure.cdn",
            "agent.mcp",
            "agent.agent_card",
            "agent.interface_links",
        },
    )


def test_release_evidence_keeps_varied_examples_and_controls() -> None:
    directory = ROOT / "validation"
    for source, signals in (
        ("machine", ["agent.mcp", "agent.agent_card", "agent.interface_links"]),
        ("provider", ["infrastructure.cdn"]),
    ):
        report = json.loads((directory / f"results-2026-12-16-{source}-followup.json").read_text())
        for signal in signals:
            checks = [r for r in report["results"] if r["signal"] == signal]
            assert all(r["result"] == "match" for r in checks)
            for state in ("observed", "no_evidence"):
                assert len({r["case"] for r in checks if r["actual_outcome"] == state}) >= 2
    cases = json.loads((directory / "crawler-followup.json").read_text())["cases"]
    for field in ("tags", "uses"):
        for positive in (True, False):
            assert (
                len(
                    {
                        case["url"].split("/")[2]
                        for case in cases
                        if case[field] is not None and bool(case[field]) is positive
                    }
                )
                >= 2
            )
    panel = json.loads((directory / "access-panel.json").read_text())["cases"]
    assert {str(c["denied"]) for c in panel} >= {"None", "all", "[]"}
    assert sum(isinstance(c["denied"], list) and bool(c["denied"]) for c in panel) >= 4


def test_browser_ready_scope_has_changed_unchanged_and_failed_predictions() -> None:
    directory = ROOT / "validation"
    checked = {}
    for labels_name, report_name in (
        ("2026-11-30-browser-article", "2026-11-30-browser-article"),
        ("2026-11-30-article-paragraphs", "2026-11-30-article-paragraphs-confirm"),
        ("2026-11-30-article-prose", "2026-11-30-article-prose"),
        ("2026-12-01-mchorse-article", "2026-12-01-mchorse-article"),
    ):
        labels = (directory / f"labels-{labels_name}.json").read_bytes()
        report = json.loads((directory / f"results-{report_name}.json").read_text())
        assert report["mode"] == "live_capture"
        assert hashlib.sha256(labels).hexdigest() == report["labels_sha256"]
        for row in report["results"]:
            assert row["signal"] == "crawler.browser_http_difference"
            assert row["value_path"] == ["article_paragraphs_changed"]
            checked[row["case"]] = (row["actual_value"], row["result"])
    assert checked == {
        "mdn-word-count": (True, "match"),
        "mdn-static-article": (False, "match"),
        "letterharbor-free": (False, "match"),
        "ncase-autumn-polarization": (False, "mismatch"),
        "mchorse-hidden-section": (True, "match"),
    }


@pytest.mark.parametrize("tranche", READY_REPORTS)
def test_ready_report_has_integrity_and_varied_cases(tranche: str) -> None:
    scope_name = {
        "specs": "priority",
        "login": "priority",
        "purposes": "priority",
        "licenses": "priority",
        "html": "html-dns",
        "dns": "html-dns",
        "feeds": "access",
        "language": "discovery",
        "ai-root": "access-evidence",
        "disposition": "access-evidence",
    }.get(tranche, tranche)
    date = (
        "2026-11-28" if tranche in {"core", "discovery", "language", "responses"} else "2026-11-29"
    )
    scope = (ROOT / f"docs/readiness-{scope_name}.md").read_text()
    report = json.loads((ROOT / f"validation/results-{date}-{tranche}.json").read_text())
    labels = ROOT / f"validation/labels-{date}-{tranche}.json"
    assert report["labels_sha256"] == hashlib.sha256(labels.read_bytes()).hexdigest()
    assert report["counts"] == {"match": len(report["results"])}
    for signal in READY_REPORTS[tranche]:
        assert f"`{signal}`" in scope
        rows = [row for row in report["results"] if row["signal"] == signal]
        assert all(row["result"] == "match" for row in rows)
        assert len({json.dumps(row["expected_value"]) for row in rows}) >= 2
        assert len({row["case"] for row in rows}) >= 3
        if tranche in {"html", "dns", "feeds"} or signal in {
            "metadata.canonical_url",
            "metadata.open_graph",
            "metadata.html_language",
        }:
            assert len({row["case"] for row in rows if row["expected_outcome"] == "observed"}) >= 2
            assert (
                len({row["case"] for row in rows if row["expected_outcome"] == "no_evidence"}) >= 2
            )


@pytest.mark.parametrize("signal", READY_REPORTS["rules"])
def test_rule_comparisons_cover_presence_absence_and_unavailable(signal: str) -> None:
    rows = json.loads((ROOT / "validation/results-2026-11-29-rules.json").read_text())["results"]
    cases = [row for row in rows if row["signal"] == signal]
    for category in (None, True, False):
        assert (
            len(
                {
                    row["case"]
                    for row in cases
                    if (None if row["expected_value"] is None else bool(row["expected_value"]))
                    is category
                }
            )
            >= 2
        )


def test_historical_priorities_were_distinct_and_unfinished_at_publication() -> None:
    report = (ROOT / "docs/readiness-access-evidence.md").read_text()
    priorities = re.findall(r"^\| (\d+) \| `([a-z_.]+)`", report, re.MULTILINE)
    assert [int(rank) for rank, _ in priorities] == list(range(1, 11))
    fields = {field for _, field in priorities}
    ready = set.union(
        *(
            group
            for key, group in READY_REPORTS.items()
            if key not in {"purposes", "licenses", "specs", "login"}
        )
    )
    assert len(fields) == 10 and fields <= set(SIGNAL_KEYS) - ready


def test_login_claim_correction_uses_unchanged_labels() -> None:
    final, before = [
        json.loads((ROOT / f"validation/results-2026-11-29-disposition{suffix}.json").read_text())
        for suffix in ("", "-before")
    ]
    assert final["labels_sha256"] == before["labels_sha256"]
    assert [(r["case"], r["signal"]) for r in before["results"] if r["result"] != "match"] == [
        ("fixture-auth-header", "human.login_required")
    ]
    assert final["counts"] == {"match": len(final["results"])}


def test_license_repair_uses_the_same_zenodo_label() -> None:
    before, after = [
        json.loads((ROOT / f"validation/results-2026-11-29-licenses{suffix}.json").read_text())
        for suffix in ("-unfixed", "")
    ]
    assert before["labels_sha256"] == after["labels_sha256"]
    assert [r["case"] for r in before["results"] if r["result"] != "match"] == ["zenodo-license"]
    assert after["counts"] == {"match": 6}


def test_operator_purpose_checks_cover_every_reviewed_name() -> None:
    catalog = json.loads((ROOT / "src/web_openness/data/operator-purposes.json").read_text())
    labels = json.loads((ROOT / "validation/labels-2026-11-29-purposes.json").read_text())["labels"]
    names = {
        row["value_path"][1]
        for row in labels
        if row["value_path"][:1] == ["operator_purposes"] and row["expected_value"] is not None
    }
    assert names == set(catalog["tokens"])


def test_refusal_counts_cover_zero_partial_full_and_page_skip() -> None:
    rows = json.loads((ROOT / "validation/results-2026-11-29-access.json").read_text())["results"]
    for code, fractions in [(403, {0, 0.5, 1}), (429, {0, 0.5})]:
        values = [
            r["actual_value"] for r in rows if r["signal"] == f"crawler.http_{code}_frequency"
        ]
        assert {v["rate"] for v in values} >= fractions
        assert sum(v["count"] > 0 for v in values) >= 2
    assert {r["actual_value"] for r in rows if r["signal"] == "human.rate_limited"} == {
        None,
        False,
        True,
    }


def test_challenge_correction_uses_unchanged_independent_labels() -> None:
    labels = (ROOT / "validation/labels-2026-11-29-challenge-pair.json").read_bytes()
    for suffix, counts in [("before", {"match": 3, "mismatch": 1}), ("pair", {"match": 4})]:
        report = json.loads(
            (ROOT / f"validation/results-2026-11-29-challenge-{suffix}.json").read_text()
        )
        assert report["labels_sha256"] == hashlib.sha256(labels).hexdigest()
        assert report["counts"] == counts


def test_human_guide_covers_registry_without_inventing_progress() -> None:
    guide = json.loads((ROOT / "docs/signal-guide.json").read_text())
    assert set(guide["fields"]) == set(SIGNAL_KEYS)
    for field in guide["fields"].values():
        assert set(field) == {"label", "access", "kind", "answers"}
        assert field["label"] and field["answers"]
        assert field["kind"] in {"Declaration", "Observation", "Hint", "Context"}
        assert field["access"] and set(field["access"]) <= guide["access_types"].keys()


def test_security_header_ready_coverage_is_per_component() -> None:
    labels = json.loads((ROOT / "validation/labels-2026-11-28-responses.json").read_text())[
        "labels"
    ]
    rows = [row for row in labels if row["signal"] == "infrastructure.security_headers"]
    for header in (
        "content-security-policy",
        "permissions-policy",
        "referrer-policy",
        "strict-transport-security",
        "x-content-type-options",
        "x-frame-options",
    ):
        assert len({row["case"] for row in rows if header in row["expected_value"]}) >= 2
        assert len({row["case"] for row in rows if header not in row["expected_value"]}) >= 2


def test_provider_label_correction_preserves_original_mismatches() -> None:
    initial = json.loads((ROOT / "validation/results-2026-11-28-providers.json").read_text())
    corrected = json.loads(
        (ROOT / "validation/results-2026-11-28-providers-reviewed.json").read_text()
    )
    assert initial["counts"] == {"match": 30, "mismatch": 2}
    assert corrected["counts"] == {"match": 32}
    labels = ROOT / "validation/labels-2026-11-28-providers-reviewed.json"
    assert corrected["labels_sha256"] == hashlib.sha256(labels.read_bytes()).hexdigest()
