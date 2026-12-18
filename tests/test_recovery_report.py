"""Recovery is supplemental: no policy transfer, duplicated gains, or moving denominators."""

import json
from copy import deepcopy
from importlib import import_module
from pathlib import Path
from typing import Any

import pytest


@pytest.fixture
def report(monkeypatch: pytest.MonkeyPatch) -> Any:
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1]))
    return import_module("scripts.recovery_report")


def row(host: str, *observations: dict[str, Any]) -> dict[str, Any]:
    return {
        "host": host,
        "stage": "rules",
        "end": "observed",
        "dispatch": [],
        "status": [],
        "observations": list(observations),
    }


def test_counts_domains_once_and_keeps_host_and_landing_scope(report: Any, tmp_path: Path) -> None:
    html = {"result": "html"}
    baseline = {
        "a.org": {"host": "a.org", "rules": "redirect"},
        "b.org": {"host": "b.org", "rules": "parsed", "home": {"result": "redirect"}},
        "c.org": {"host": "c.org", "rules": "missing", "home": html},
        "d.org": {"host": "d.org", "rules": "redirect"},
    }
    original = deepcopy(baseline)
    other = {"host": "www.a.org", "rules": "parsed", "home": html, "label_check": "consistent"}
    a = row("a.org", {"host": "a.org", "rules": "redirect"}, other, other)
    b = row("b.org", {"host": "b.org", "rules": "missing", "home": html, "landing": "/fr/"})
    b["stage"] = "home"
    a["dispatch"] = ["2026-12-18T01:00:00+00:00", "2026-12-18T01:00:12+00:00"]
    b["dispatch"] = ["2026-12-18T01:00:03+00:00"]
    results = {"b.org": b, "a.org": a}
    data = report.publish(baseline, results, tmp_path, eligible=3)
    assert baseline == original
    assert (data["planned"], data["recorded"], data["eligible"]) == (4, 2, 3)
    assert data["rules"]["before"] == 2 and data["rules"]["after"] == 3
    assert data["rules"]["split"] == {"changed_root": 1}
    assert data["home"]["before"] == 1 and data["home"]["after"] == 3
    assert data["home"]["gain_pp"] == 50 and data["rules"]["gain_pp"] == 25
    assert data["home"]["split"] == {"changed_root": 1, "same_landing": 1}
    assert data["labels"] == {"consistent": 1}
    assert data["min_site_gap_s"] == 12 and data["min_global_gap_s"] == 3
    assert json.loads((tmp_path / "coverage.json").read_bytes()) == data
    rows = [json.loads(s) for s in (tmp_path / "recovered.jsonl").read_text().splitlines()]
    assert rows == [a, b]
    assert "+50 pp" in (tmp_path / "progress.md").read_text()


def test_no_false_success_on_redirect_rate_limit_and_error(report: Any, tmp_path: Path) -> None:
    original: dict[str, dict[str, Any]] = {"a.org": {}, "b.org": {}}
    empty = report.publish(original, {}, tmp_path, eligible=2)
    assert empty["dispatches"] == 0 and empty["min_global_gap_s"] is None
    (tmp_path / "STOP").touch()
    a = row("a.org", {"host": "www.a.org", "rules": "redirect", "home": {"result": "truncated"}})
    a["status"] = [302, 429]
    b = {**row("b.org"), "end": "interrupted"}
    data = report.publish(original, {"a.org": a, "b.org": b}, tmp_path, eligible=2)
    assert data["rules"]["added"] == data["home"]["added"] == 0
    assert data["rate_limited"] == data["errors"] == 1
    assert data["stop_file"] and "Paused" in (tmp_path / "progress.md").read_text()


def test_reject_off_domain_or_out_of_frame(report: Any, tmp_path: Path) -> None:
    for host, obs in (("a.org", "a.org.bad"), ("b.org", "www.b.org")):
        with pytest.raises(ValueError, match="unexpected"):
            report.publish({"a.org": {}}, {host: row(host, {"host": obs})}, tmp_path, eligible=1)
    assert not list(tmp_path.iterdir())
