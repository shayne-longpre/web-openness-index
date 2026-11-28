import hashlib
import json
import re
from pathlib import Path

import pytest

from web_openness.signals import SIGNAL_KEYS

ROOT = Path(__file__).resolve().parents[1]
READY_REPORTS = {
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
}


def test_signal_table_covers_registry_exactly_once() -> None:
    path = Path(__file__).resolve().parents[1] / "docs" / "signals.md"
    rows = re.findall(r"^\| `([a-z_]+\.[a-z_0-9]+)` \|.*$", path.read_text(), re.MULTILINE)
    assert len(rows) == len(set(rows))
    assert set(rows) == set(SIGNAL_KEYS)


def test_ready_labels_have_scopes_and_varied_matching_evidence() -> None:
    table = (ROOT / "docs/signals.md").read_text()
    ready = set(re.findall(r"^\| `([^`]+)` \|.*\| Ready \|$", table, re.MULTILINE))
    assert ready == set.union(*READY_REPORTS.values())


@pytest.mark.parametrize("tranche", READY_REPORTS)
def test_ready_report_has_integrity_and_varied_cases(tranche: str) -> None:
    scope_name = "core" if tranche == "core" else "discovery"
    scope = (ROOT / f"docs/readiness-{scope_name}.md").read_text()
    report = json.loads((ROOT / f"validation/results-2026-11-28-{tranche}.json").read_text())
    labels = ROOT / f"validation/labels-2026-11-28-{tranche}.json"
    assert report["labels_sha256"] == hashlib.sha256(labels.read_bytes()).hexdigest()
    assert report["counts"] == {"match": len(report["results"])}
    for signal in READY_REPORTS[tranche]:
        assert f"`{signal}`" in scope
        rows = [row for row in report["results"] if row["signal"] == signal]
        assert all(row["result"] == "match" for row in rows)
        assert len({json.dumps(row["expected_value"]) for row in rows}) >= 2
        assert len({row["case"] for row in rows}) >= 3
        if signal in {"metadata.canonical_url", "metadata.open_graph", "metadata.html_language"}:
            assert len({row["case"] for row in rows if row["expected_outcome"] == "observed"}) >= 2
            assert (
                len({row["case"] for row in rows if row["expected_outcome"] == "no_evidence"}) >= 2
            )


def test_human_guide_covers_registry_without_inventing_progress() -> None:
    guide = json.loads((ROOT / "docs/signal-guide.json").read_text())
    assert set(guide["fields"]) == set(SIGNAL_KEYS)
    for field in guide["fields"].values():
        assert set(field) == {"label", "access", "kind", "answers"}
        assert field["label"] and field["answers"]
        assert field["kind"] in {"Declaration", "Observation", "Hint", "Context"}
        assert field["access"] and set(field["access"]) <= guide["access_types"].keys()
