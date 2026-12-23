"""A known gap is not an answer. A dated archive answer is not a current visit."""

from importlib import import_module
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

AT = "2026-12-02T00:00:00+00:00"
HOST = "www.example.org"
KEY = "human.paywall_detected"
RELEASE = "CC-MAIN-2026-51"


@pytest.fixture
def audit(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1]))
    return import_module("scripts.pilot_coverage")


def sample(audit: ModuleType, review: str = "eligible") -> tuple[dict[str, Any], ...]:
    target = dict(host=HOST, domain="example.org", review_status=review)
    profile = dict(
        sample=HOST,
        domain="example.org",
        review=review,
        labels=dict(function="media", topic="news", status="directory"),
        namespace=dict(tld_type="generic", country_code=None),
        crux=dict(rank_upper=1000),
        tranco_rank=None,
        corpus={},
        radar=None,
    )
    row = dict(
        sample=HOST,
        domain="example.org",
        review=review,
        source="wave",
        at=AT,
        measured=0,
        cells={k: {"status": "unknown"} for k in audit.KEYS},
        outcome="html" if review == "eligible" else review,
    )
    capture = dict(
        host=HOST,
        kind="page",
        page_at=AT,
        page_status=200,
        digest="digest",
        outcome="measured",
        release=RELEASE,
        cells={KEY: dict(status="no_evidence")},
    )
    return target, profile, row, capture


def old(capture: dict[str, Any]) -> dict[str, Any]:
    return {RELEASE: [dict(sample=HOST, captures=dict(page=capture))]}


def test_partial_and_dated_are_not_current_and_na_is_separate(audit: ModuleType) -> None:
    t, p, r, c = sample(audit)
    r["cells"][KEY] = dict(status="restricted", reason="http_403")
    r["cells"]["agent.webmcp_forms"] = dict(status="no_evidence")
    r["cells"]["agent.tool_submission"] = dict(status="not_applicable", reason="no_declared_form")
    r["cells"]["human.rendered_gates"] = dict(status="partial", value=["login"])
    r["measured"] = 1
    c["cells"]["agent.webmcp_forms"] = dict(status="observed", value=1)
    rows = list(audit.reconcile([t], [p], [r], old(c)))
    assert rows[0]["coverage"] == dict(
        measured=1, not_applicable=1, unresolved=35, historical_only=[KEY], any_dated=2
    )
    assert rows[0]["project"]["cells"][KEY]["status"] == "restricted"
    assert rows[0]["project"]["cells"]["agent.webmcp_forms"]["status"] == "no_evidence"
    assert "human.rendered_gates" in rows[0]["gaps"]["browser"]
    counts = audit.summarize(rows)
    assert counts["complete"] == 0 and counts["gap_cells"].total() == 35
    assert counts["historical_checks"] == 1 and counts["historical_only"] == 0
    assert "0 of 1 domains" in audit.markdown(counts)


def test_held_domains_and_public_index_only(audit: ModuleType) -> None:
    t, p, r, c = sample(audit, "archive_only")
    index = {RELEASE: {HOST: dict(rules=dict(status=403, at=AT))}}
    rows = list(audit.reconcile([t], [p], [r], {}, indexes=index))
    assert len(rows[0]["gaps"]["held"]) == len(audit.KEYS)
    counts = audit.summarize(rows)
    assert counts["missing"] == counts["index_only"] == counts["context"]["both"] == 1
    rows = list(audit.reconcile([t], [p], [r], old(c)))
    assert audit.summarize(rows)["historical_only"] == 1
    assert rows[0]["coverage"]["unresolved"] == 37
    with pytest.raises(ValueError, match="index"):
        list(audit.reconcile([t], [p], [r], old(c), indexes=index))


@pytest.mark.parametrize(
    "change",
    [
        {"host": "example.org"},
        {"release": "other"},
        {"kind": "rules"},
        {"page_at": "2026-12-02"},
        {"digest": ""},
        {"outcome": "unverified"},
        {"cells": {"unknown": dict(status="observed")}},
    ],
)
def test_mismatched_captures(audit: ModuleType, change: dict[str, Any]) -> None:
    t, p, r, c = sample(audit)
    with pytest.raises(ValueError):
        list(audit.reconcile([t], [p], [r], old(c | change)))


def test_panel_drift_refused(audit: ModuleType) -> None:
    t, p, r, c = sample(audit, "opt_out")
    with pytest.raises(ValueError, match="historical"):
        list(audit.reconcile([t], [p], [r], old(c)))
    with pytest.raises(ValueError, match="duplicate"):
        list(audit.reconcile([t, t], [p, p], [r, r], {}))
    with pytest.raises(ValueError):
        list(audit.reconcile([t], [p], [], {}))
    for changes in (dict(sample="example.org"), dict(host="unrelated.com"), dict(measured=5)):
        with pytest.raises(ValueError):
            list(audit.reconcile([t], [p], [r | changes], {}))
    for cell in ({"status": "maybe"}, {"status": "not_applicable"}, {"status": "observed"}):
        r["cells"][KEY] = cell
        with pytest.raises(ValueError):
            list(audit.reconcile([t], [p], [r], {}))
