import json
from copy import deepcopy
from importlib import import_module
from pathlib import Path
from typing import Any

import pytest


@pytest.fixture
def report(monkeypatch: pytest.MonkeyPatch) -> Any:
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1]))
    return import_module("scripts.wave_outcomes")


def test_challenge_takes_precedence_over_redirect(report: Any) -> None:
    row = {"rules": "redirect", "redirect_stop": "challenge_or_ambiguous"}
    assert report._reason(row, "rules_unknown") == "challenge_or_ambiguous"


def test_domain_totals_keep_prior_gains_and_do_not_count_dns_as_a_visit(
    report: Any, tmp_path: Path
) -> None:
    site = {"candidate_kind": "site"}
    targets = [{"host": h, "review": site} for h in ("a.org", "b.org", "c.org")]
    targets.append({"host": "d.org"})
    page = {
        "host": "www.a.org",
        "rules": "parsed",
        "home": {"result": "html"},
        "status": [200, 200],
    }
    rows = {
        "a.org": [{"host": "a.org", "rules": "redirect"}, page],
        "b.org": [{"host": "b.org", "rules": "missing", "home": {"result": "redirect"}}],
        "c.org": [{"host": "c.org", "rules": "redirect", "status": [301]}],
        "d.org": [{"host": "d.org", "rules": "URLSafetyError", "status": [None]}],
    }
    saved = deepcopy(rows)
    b = {"host": "www.b.org", "rules": "parsed", "home": {"result": "html"}, "status": [200, 200]}
    c = {"host": "www.c.org", "rules": "parsed", "home": {"result": "truncated"}}
    results = {
        "b.org": {"host": "b.org", "end": "home", "observations": [b, b]},
        "c.org": {"host": "c.org", "end": "home", "observations": [c]},
    }
    check = {"host": "d.org", "result": "public_address", "at": "2026-12-18T00:00:00Z"}
    (tmp_path / "dns.jsonl").write_text(json.dumps(check) + "\n")
    data = report.publish(targets, rows, results, tmp_path)
    assert rows == saved
    assert data["planned"] == 4 and data["added"] == {"rules": 1, "html": 1}
    assert data["before"]["rules"] == 2 and data["before"]["html"] == 1
    assert data["before"]["responded"] == 2
    assert json.loads((tmp_path / "outcomes.json").read_text()) == data
    panel = report.publish(
        targets,
        rows,
        results,
        tmp_path,
        origins={
            "a.org": {"https://a.org/": 1000},
            "b.org": {"https://www.b.org/": 5000},
            "d.org": {"https://www.d.org/": 1000, "https://d.org/": 5000},
        },
    )["browser_panel"]
    assert panel == {"matched": 3, "single": 2, "rules": 1, "html": 1}
    assert data["after"]["by_kind"]["site"] == {"total": 3, "responded": 3, "rules": 3, "html": 2}
    assert data["outcomes"] == {"html": 2, "partial_page": 1, "URLSafetyError": 1}
    assert data["dns"] == {"public_address": 1}
    lines = (tmp_path / "outcomes.jsonl").read_text().splitlines()
    assert len(lines) == 4 and json.loads(lines[-1])["outcome"] == "URLSafetyError"
    assert "Site or app | 3 | 3 | 3 | 2" in (tmp_path / "outcomes.md").read_text()


def test_last_outcome_separates_holds_challenges_and_refusals(report: Any, tmp_path: Path) -> None:
    rows: dict[str, dict[str, Any]] = {
        "held": {"end": "held_archive_only"},
        "excluded": {"end": "excluded", "rules": "parsed"},
        "http_403": {"rules": "other_http", "status": [403]},
        "http_429": {"rules": "parsed", "home": {"result": "other_http"}, "status": [200, 429]},
        "challenge_or_ambiguous": {"rules": "challenge_or_ambiguous", "status": [403]},
        "redirect:reason_unrecorded": {"rules": "redirect"},
        "redirect:different_site": {"rules": "redirect", "redirect_stop": "different_site"},
        "redirect:budget": {"rules": "parsed", "redirect_stop": "budget"},
        "TLSCertificateError": {"rules": "TLSCertificateError"},
        "redirect:unknown": {"rules": "redirect", "redirect_stop": "https://x.org/?secret"},
        "opt_out": {"rules": "redirect"},
    }
    targets = [{"host": f"h{i}.org"} for i in range(len(rows))]
    obs = {t["host"]: [{**t, **row}] for t, row in zip(targets, rows.values(), strict=True)}
    host = targets[-1]["host"]
    results = {host: {"host": host, "observations": [], "end": "opt_out"}}
    data = report.publish(targets, obs, results, tmp_path)
    assert data["outcomes"] == dict.fromkeys(rows, 1)
    assert data["dns"] == {}
    assert not any("secret" in p.read_text() for p in tmp_path.iterdir())


def test_reject_out_of_frame_followup_or_unrelated_dns_check(report: Any, tmp_path: Path) -> None:
    targets = [{"host": "a.org"}]
    observations = {"a.org": [{"host": "a.org", "rules": "redirect"}]}
    with pytest.raises(ValueError, match="unexpected follow-up"):
        report.publish(targets, observations, {"b.org": {}}, tmp_path)
    (tmp_path / "dns.jsonl").write_text('{"host":"a.org","result":"public_address"}')
    with pytest.raises(ValueError, match="address check"):
        report.publish(targets, observations, {}, tmp_path)
