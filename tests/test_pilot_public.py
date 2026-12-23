"""The public snapshot must be reproducible from counts, never private observations."""

import json
from importlib import import_module
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest


@pytest.fixture
def public(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1]))
    return import_module("scripts.pilot_public")


def policy(p: ModuleType, blocked: int) -> dict[str, Any]:
    return {
        key: dict(total=len(names), allowed=list(names[blocked:]), disallowed=list(names[:blocked]))
        for key, names in p.PANEL.items()
    }


def test_one_vote_per_purpose_and_site(public: ModuleType) -> None:
    policies = [policy(public, n) for n in (0, 1, 2)]
    counts = public.crawler_counts(policies)
    assert counts["search"] == counts["ai_training"] == dict(none=1, some=1, all=1)
    assert counts["ai_search"] == counts["user_requested"] == dict(none=1, some=2, all=0)
    group = policies[1]["search"]
    group["allowed"] = group["disallowed"]
    with pytest.raises(ValueError, match="bot panel"):
        public.crawler_counts(policies)
    del policies[1]["search"]
    with pytest.raises(ValueError, match="purpose"):
        public.crawler_counts(policies)


@pytest.fixture
def pilot(public: ModuleType) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    def visit(page: str) -> dict[str, Any]:
        cells: dict[str, Any] = {key: dict(status="unknown") for key in public.KEYS}
        if page != "timeout":
            cells["crawler.purpose_policies"] = dict(status="observed", value=policy(public, 1))
        if page == "html":
            cells["human.paywall_detected"] = dict(status="no_evidence")
            cells["agent.tool_submission"] = dict(status="not_applicable", reason="private-reason")
        return dict(rules_outcome="parsed", page_outcome=page, cells=cells)

    rows: list[dict[str, Any]] = [
        dict(sample=f"private-{i}.test", domain=f"private-{i}.test", project=visit(page))
        for i, page in enumerate(("html", "refused", "timeout"))
    ]
    data: dict[str, Any] = dict(as_of="first", quality=public.quality.totals(rows))
    baseline = dict(public.progress.compare(rows, data, []), label="Baseline")
    rows[0]["followup"] = dict(measurement=visit("refused"))
    rows[1]["followup"] = dict(measurement=visit("html"))
    data.update(as_of="second", quality=public.quality.totals(rows))
    data["usable"] = public.progress.whole_panel([rows[1]])
    data["browser_evidence"] = import_module("scripts.pilot_browser_evidence").summary(rows)
    data["rounds"] = public.progress.series(rows, data, [baseline])
    return rows, data


def test_coverage_uses_latest_visit_and_distinguishes_na(public: ModuleType, pilot: Any) -> None:
    report = public.snapshot(*pilot)
    assert report["outcomes"] == dict(html=1, stops=1, unresolved=1)
    assert report["rules"]["sites"] == 2
    assert report["rules"]["counts"]["search"]["some"] == 2
    indicators = report["indicators"]
    assert {i["key"] for i in indicators if i["core"]} == public.progress.CORE
    by_key = {i["key"]: i["coverage"] for i in indicators}
    assert len(by_key) == len(indicators) == len(public.KEYS)
    assert by_key["human.paywall_detected"] == {
        "panel": dict(answered=1, na=0),
        "fixed": dict(answered=0, na=0),
        "usable": dict(answered=1, na=0),
    }
    assert by_key["agent.tool_submission"]["fixed"] == dict(answered=0, na=0)
    assert by_key["agent.tool_submission"]["usable"] == dict(answered=0, na=1)


def test_private_diagnostics_are_not_published(public: ModuleType, pilot: Any) -> None:
    rows, data = pilot
    stats = data["browser_evidence"]
    stats["by_check"]["private-check"] = {"unknown": 1}
    stats["by_check"]["human.rendered_gates"]["private-key"] = 1
    stats["tool_check"] = dict(eligible=1, debug="private-host")
    stats["repeated"]["debug"] = "private-url"
    stats["screens"] = dict(attempted=1, frontmost=1, text="private-content")
    stats["prose_check"] = dict(works=dict(url="private-url"))
    report = public.snapshot(rows, data)
    assert "private-" not in json.dumps(report)
    assert report["browser"]["tools"]["eligible"] == 1
    stats["tool_check"]["eligible"] = "private-host"
    with pytest.raises(ValueError, match="browser count"):
        public.snapshot(rows, data)


def test_stale_counts_are_rejected(public: ModuleType, pilot: Any) -> None:
    rows, data = pilot
    data["usable"]["answered"]["human.paywall_detected"] = 0
    with pytest.raises(ValueError, match="panel"):
        public.snapshot(rows, data)
    data["usable"]["answered"]["human.paywall_detected"] = 1
    data["browser_evidence"]["by_check"]["human.rendered_gates"]["unknown"] = 2
    with pytest.raises(ValueError, match="usable pages"):
        public.snapshot(rows, data)


def test_screen_and_work_totals_must_reconcile(public: ModuleType, pilot: Any) -> None:
    rows, data = pilot
    stats = data["browser_evidence"]
    stats["screens"] = dict(attempted=1, frontmost=1, text_only=1)
    with pytest.raises(ValueError, match="comparison counts"):
        public.snapshot(rows, data)
    stats["screens"]["text_only"] = 0
    stats["prose_check"] = dict(works=dict(current=0, additional=1))
    with pytest.raises(ValueError, match="comparison counts"):
        public.snapshot(rows, data)
