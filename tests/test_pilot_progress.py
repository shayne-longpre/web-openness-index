"""Progress follows questions across a fixed panel, not a shifting set of successes."""

from copy import deepcopy
from importlib import import_module
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest


@pytest.fixture
def progress(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1]))
    return import_module("scripts.pilot_progress")


def panel(p: ModuleType) -> list[dict[str, Any]]:
    def row(host: str, page: str) -> dict[str, Any]:
        cells = {k: {"status": "no_evidence" if k in p.CORE else "unknown"} for k in p.KEYS}
        cells["agent.tool_submission"] = dict(status="not_applicable", reason="no_declared_form")
        cells["human.source_text"] = dict(status="partial")
        return dict(
            sample=host,
            domain=host,
            project=dict(rules_outcome="parsed", page_outcome=page, cells=cells),
        )

    rows = [row("one.test", "html"), row("two.test", "refused")]
    rows[1]["project"]["cells"]["human.paywall_detected"] = dict(status="unknown")
    return rows


def test_thresholds_do_not_round_up(progress: ModuleType) -> None:
    group = dict(sites=1000, answered=dict(a=999, b=1000, c=990, d=989))
    assert progress.at_least(group, 100) == 1
    assert progress.at_least(group, 99) == 3
    assert progress.at_least(dict(sites=0, answered={"a": 0}), 100) == 0


def test_snapshot_and_fixed_subset(progress: ModuleType, tmp_path: Path) -> None:
    rows = panel(progress)
    data = dict(quality=progress.quality.totals(rows), as_of="first")
    path = progress.freeze(tmp_path, "Round 1", rows, data)
    original = path.read_bytes()
    with pytest.raises(ValueError, match="already saved"):
        progress.freeze(tmp_path, "Round 1", rows, data)
    history = progress.history(tmp_path)
    first = history[0]
    assert first["fixed"] == [0]
    assert len(progress.CORE) == 10 and set(progress.KEYS) >= progress.CORE
    assert progress.at_least(first["panel"], 100) == 9
    assert progress.at_least(first["pages"], 100) == 10
    assert first["panel"]["core"] == 1
    # Same number of HTML responses, but the sites swap places.
    rows[0]["project"], rows[1]["project"] = rows[1]["project"], rows[0]["project"]
    later = dict(quality=progress.quality.totals(rows), as_of="second")
    now = progress.compare(rows, later, history)
    assert now["pages"]["core"] == 0 and now["panel"]["core"] == 1
    assert path.read_bytes() == original
    assert len(progress.history(tmp_path)) == 1
    report = import_module("scripts.pilot_scorecard")
    table = report.progress_table([first, dict(now, label="Now")], first["panel"])
    assert "| Round 1 | **10/37**" in table and "| Now | **9/37**" in table
    with pytest.raises(ValueError, match="panel or indicator"):
        progress.compare(rows[::-1], later, history)
    with pytest.raises(ValueError, match="duplicate"):
        progress.compare([rows[0], rows[0]], later, history)
    progress.freeze(tmp_path, "Round 2", rows, later)
    saved = progress.history(tmp_path)
    assert progress.series(rows, later, saved) == [first, dict(now, label="Now")]
    assert len(progress.series(rows, dict(later, as_of="third"), saved)) == 3
    corrupt = deepcopy(history)
    corrupt[0]["panel"]["answered"]["human.source_text"] = 1
    with pytest.raises(ValueError, match="totals disagree"):
        progress.compare(rows, later, corrupt)
    with pytest.raises(ValueError, match="does not match panel"):
        progress.freeze(tmp_path, "Stale", rows, dict(data, quality={}))


def test_report_order_does_not_depend_on_receipt_order(progress: ModuleType) -> None:
    matrix = import_module("scripts.pilot_matrix")
    rules = progress.Counter(["timeout", "dns_error"])
    pages = progress.Counter(["html", "redirect"])
    rows = list(matrix.outcome_rows(rules, pages))
    reversed_rules = progress.Counter(reversed(rules))
    reversed_pages = progress.Counter(reversed(pages))
    assert rows == list(matrix.outcome_rows(reversed_rules, reversed_pages))


def test_round_with_only_new_evidence_is_not_an_old_coverage_gain(
    progress: ModuleType, tmp_path: Path
) -> None:
    rows = panel(progress)
    data: dict[str, Any] = dict(quality=progress.quality.totals(rows), as_of="first")
    progress.freeze(tmp_path, "Original", rows, data)
    progress.freeze(tmp_path, "Prior", rows, data)
    data["browser_evidence"] = {"by_check": {"gates": {"unknown": 1}}}
    saved = progress.history(tmp_path)
    rounds = progress.series(rows, data, saved)
    assert [r["label"] for r in rounds] == ["Original", "Prior", "Now"]
    card = import_module("scripts.pilot_scorecard")
    assert "no change" in card.changes(dict(data, rounds=rounds), rounds[-2])
    data["rounds"] = rounds
    progress.freeze(tmp_path, "Review", rows, data)
    assert progress.series(rows, data, progress.history(tmp_path)) == rounds

    data["rounds"][-1]["pages"]["core"] = 0
    with pytest.raises(ValueError, match="rebuild"):
        progress.freeze(tmp_path, "Stale", rows, data)
    saved[0]["pages"]["answered"]["human.source_text"] = 1
    with pytest.raises(ValueError, match="cannot fit"):
        progress.compare(rows, data, saved)
    saved = progress.history(tmp_path)
    saved[0]["outcomes"]["html"] = -1
    with pytest.raises(ValueError, match="partition"):
        progress.compare(rows, data, saved)
