"""Account for the whole roster, even when only a few visits have finished."""

import json
from importlib import import_module
from pathlib import Path
from typing import Any

import pytest


@pytest.fixture
def report(monkeypatch: pytest.MonkeyPatch) -> Any:
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1]))
    return import_module("scripts.pilot_report")


def target(host: str, review: str = "eligible", band: int = 1000) -> dict[str, Any]:
    return dict(
        host=host,
        domain=host.removeprefix("www."),
        review_status=review,
        stratum_upper=band,
        url=f"https://{host}/",
    )


def visit(host: str, *obs: dict[str, Any], end: str = "home") -> dict[str, Any]:
    return dict(
        host=host,
        end=end,
        observations=obs,
        dispatch=[],
        status=[code for r in obs for code in r["status"]],
    )


def test_partial_results_only_count_the_chosen_address_as_exact(
    report: Any, tmp_path: Path
) -> None:
    targets = [
        target("www.a.org"),
        target("b.org"),
        target("c.org", band=10000),
        target("d.org", "archive_only"),
        target("e.org", "prior_sample"),
    ]
    first = report.publish(targets, {}, tmp_path)
    assert first["attempted"] == 0 and first["pending"] == 3 and first["min_site_gap_s"] is None
    page = {
        "host": "a.org",
        "rules": "parsed",
        "status": [200, 200],
        "home": {"result": "html", "quality": "script_shell", "text": "private_marker"},
    }
    a = visit("www.a.org", {"host": "www.a.org", "rules": "redirect", "status": [301]}, page)
    b = visit(
        "b.org",
        {
            "host": "b.org",
            "rules": "missing",
            "status": [404, 200],
            "home": {"result": "html", "quality": "static_text"},
        },
    )
    a["dispatch"] = [f"2026-12-18T01:00:{s}+00:00" for s in ("00", "10", "20")]
    b["dispatch"] = [f"2026-12-18T01:00:{s}+00:00" for s in ("02.750", "13")]
    data = report.publish(targets, {"b.org": b, "www.a.org": a}, tmp_path)
    assert (data["planned"], data["eligible"], data["recorded"], data["pending"]) == (5, 3, 2, 1)
    assert data["responded"] == data["attempted"] == data["rules"] == data["html"] == 2
    assert data["exact_html"] == data["exact_rules"] == data["static_text"] == 1
    assert data["dispatches"] == 5 and data["min_global_gap_s"] == 2.75
    assert data["min_site_gap_s"] == 10 and data["by_stratum"]["10000"]["pending"] == 1
    assert data["outcomes"] == {"html": 2, "archive_only": 1, "prior_sample": 1, "pending": 1}
    assert json.loads((tmp_path / "coverage.json").read_text()) == data
    rows = [json.loads(s) for s in (tmp_path / "outcomes.jsonl").read_text().splitlines()]
    assert [r["host"] for r in rows] == [t["host"] for t in targets]
    assert rows[0]["last_host"] == "a.org" and not rows[0]["exact_html"]
    for file in tmp_path.iterdir():
        text = file.read_text()
        assert "private_marker" not in text and "https://" not in text


def test_distinguish_refusals_failures_and_empty_claims(report: Any, tmp_path: Path) -> None:
    entries = [
        visit("a.org", dict(host="a.org", rules="other_http", status=[403]), end="rules_unknown"),
        visit(
            "b.org",
            dict(
                host="b.org",
                rules="parsed",
                status=[200, 403],
                home={"result": "challenge_or_ambiguous"},
            ),
        ),
        visit(
            "c.org", dict(host="c.org", rules="DNSNoAddress", status=[None]), end="rules_unknown"
        ),
        visit("d.org", dict(host="d.org", rules="other_http", status=[429]), end="rules_unknown"),
        visit(
            "e.org",
            dict(host="e.org", rules="redirect", status=[302], redirect_stop="different_site"),
            end="rules_unknown",
        ),
        visit("f.org", dict(host="f.org", rules="ReadTimeout", status=[None]), end="rules_unknown"),
        visit("g.org", end="interrupted"),
        visit("h.org", end="opt_out"),
    ]
    (tmp_path / "STOP").touch()
    results = {r["host"]: r for r in entries}
    data = report.publish([target(h) for h in results], results, tmp_path)
    assert (data["recorded"], data["attempted"], data["responded"]) == (8, 6, 4)
    assert data["rate_limited"] == data["errors"] == data["rules"] == 1
    assert data["outcomes"]["redirect:different_site"] == 1
    assert sum(data["gaps"].values()) == len(data["gaps"]) == 6
    assert data["html"] == data["static_text"] == 0
    text = (tmp_path / "progress.md").read_text()
    assert "Paused" in text and "Rules file:" in text and "Page:" in text


def test_reject_inconsistent_or_unreviewed_results(report: Any, tmp_path: Path) -> None:
    a = target("a.org")
    v = visit("a.org", dict(host="a.org", rules="parsed", status=[200]), end="excluded")
    for targets, result in [
        ([target("a.org", "needs_review")], v),
        ([target("a.org", "archive_only")], v),
        ([a, target("www.a.org")], v),
        ([a], {**v, "host": "b.org"}),
        ([a], {**v, "dispatch": ["2026-01-01T00:00:00"]}),
        ([a], visit("a.org", dict(host="login.a.org", rules="parsed", status=[200]))),
    ]:
        with pytest.raises(ValueError):
            report.publish(targets, {"a.org": result}, tmp_path)
    assert not list(tmp_path.iterdir())


def test_purpose_denominators_skip_missing_rules_and_alternate_hosts(
    report: Any, tmp_path: Path
) -> None:
    rows = [target(h) for h in ("a.org", "b.org", "c.org", "d.org", "e.org")]

    def rules(host: str, bots: list[str]) -> dict[str, Any]:
        return {"host": host, "rules": "parsed", "root_excludes": bots, "status": [200]}

    results = {
        "a.org": visit("a.org", rules("a.org", ["gptbot", "claudebot"])),
        "b.org": visit("b.org", rules("b.org", ["gptbot", "googlebot"])),
        "c.org": visit("c.org", rules("c.org", [])),
        "d.org": visit(
            "d.org", dict(host="d.org", rules="missing", status=[404], root_excludes=[])
        ),
        "e.org": visit(
            "e.org",
            dict(host="e.org", rules="redirect", status=[301]),
            rules("www.e.org", ["gptbot"]),
        ),
    }
    data = report.publish(rows, results, tmp_path)
    assert data["rules"] == 5 and data["exact_rules"] == 4
    assert data["policies"]["ai_training"] == {"all": 1, "some": 1, "none": 1}
    assert data["policies"]["search"] == {"some": 1, "none": 2}
    assert data["policies"]["user_requested"] == {"none": 3}
    assert "AI training | 2 | 1 | 1 | 1" in (tmp_path / "progress.md").read_text()
