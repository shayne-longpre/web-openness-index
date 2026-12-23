"""One final redirect reason per site, independent of the collection wave."""

from importlib import import_module
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest


@pytest.fixture
def audit(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1]))
    return import_module("scripts.pilot_redirect_audit")


def visit(host: str, source: str, *, rules: bool = False) -> dict[str, Any]:
    return dict(
        sample=host,
        host=host,
        source=source,
        at="2026-12-20T17:00:00Z",
        rules_outcome="redirect" if rules else "parsed",
        rules_status=301 if rules else 200,
        page_outcome="not_attempted" if rules else "redirect",
        page_status=None if rules else 302,
    )


def test_one_final_stop_per_domain_without_url_leakage(
    audit: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    first = visit("a.org", "crux-wave-1")
    hop = dict(at=first["at"], status=302, redirect_stop="different_site")
    monkeypatch.setattr(
        audit.pilot_sources, "primary", lambda t: dict(host=t["host"], requests=[hop])
    )
    rows: list[dict[str, Any]] = [dict(sample="a.org", project=first)]
    for host, page, stops in (
        ("b.org", "not_attempted", ["alternate_rules_path"]),
        ("c.org", "redirect", ["https://example.org/?secret=private"]),
        ("d.org", "html", ["different_site"]),
    ):
        after = visit(host, "paired", rules=page == "not_attempted")
        after["page_outcome"] = page
        rows.append(
            dict(
                sample=host,
                project=visit(host, "crux-wave-1"),
                followup=dict(measurement=after, stops=stops),
            )
        )
    targets = {r["sample"]: dict(host=r["sample"]) for r in rows}
    data = audit.audit(rows, targets)
    assert data["rules"] == {"alternate_rules_path": 1}
    assert data["page"] == {"different_site": 1, "unknown": 1}
    report = audit.markdown(data)
    assert "private" not in report and "**Total** | 1 | 2" in report
    with pytest.raises(ValueError, match="audit sample"):
        audit.audit([*rows, rows[0]], targets)
    hop["at"] = "2026-12-21T17:00:00Z"
    with pytest.raises(ValueError, match="changed redirect receipt"):
        audit.audit(rows, targets)


def test_recovery_uses_its_own_receipt(audit: ModuleType, monkeypatch: pytest.MonkeyPatch) -> None:
    host = "a.org"
    m = visit(host, "recovery")
    hop = dict(at=m["at"], status=302, redirect_stop="account_path")
    raw = dict(result=dict(host=host), visits=[dict(host=host, requests=[hop])])
    monkeypatch.setattr(audit.pilot_sources, "_read", lambda path: raw)
    row = dict(sample=host, project=visit(host, "crux-wave-1"), followup=dict(measurement=m))
    assert audit.audit([row], {host: {}})["page"] == {"account_path": 1}


def test_site_identity_is_dated_exact_host_and_never_transfers_scores(audit: ModuleType) -> None:
    m = visit("a.org", "paired")
    m.update(page_status=301, redirect_host="b.org", cells={"access": {"status": "unknown"}})
    row: dict[str, Any] = dict(
        sample="a.org", project=m, followup=dict(measurement=m, stops=["different_site"])
    )
    targets: dict[str, Any] = {"a.org": {}}
    before, after = "2026-11-07T11:00:00Z", "2026-12-21T11:00:00Z"
    listings = [dict(host=h, version=before, category="Q1") for h in ("a.org", "b.org")]
    past = dict(at=before, status=301, redirect_host="b.org")
    archives = {
        "other_host": {"www.a.org": {"page": past}},
        "other_stage": {"a.org": {"rules": past}},
        "future": {"a.org": {"page": dict(past, at=after)}},
    }

    def score() -> Any:
        return audit.review([row], targets, archives=archives, listings=listings)[1]

    assert score()["permanent_route"] == 1
    assert not row["site_identity"]["history"]
    archives["prior"] = {"a.org": {"page": past}}
    stats = score()
    assert stats["migration_candidate"] == 1
    assert row["site_identity"]["wikidata_item"] == "Q1"
    assert list(row["site_identity"]["history"]) == ["prior"]
    report = audit.identity_markdown(stats)
    assert "a.org" not in report and "b.org" not in report
    listings[-1]["version"] = after
    assert score()["permanent_route"] == 1
    assert "wikidata_item" not in row["site_identity"]
    del m["redirect_host"]
    stats = score()
    assert stats["known_destination"] == 0 and stats["archived_page"] == 1
    assert "redirect_host" not in m and m["cells"] == {"access": {"status": "unknown"}}


def test_same_site_alias_is_not_a_move_and_unrelated_host_is_rejected(audit: ModuleType) -> None:
    m = visit("a.org", "paired")
    m.update(host="www.a.org", page_outcome="html")
    row = dict(sample="a.org", project=m)
    assert audit.review([row], {"a.org": {}}, archives={}, listings=[])[1] == {"www_alias": 1}
    assert row["site_identity"] == {"kind": "www_alias"}
    m["host"] = "a.org.example.net"
    with pytest.raises(ValueError, match="outside the sampled site"):
        audit.review([row], {"a.org": {}}, archives={}, listings=[])


def test_redirect_lookup_includes_cached_destination_outside_the_sample(
    audit: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    m = visit("a.org", "paired")
    m.update(page_status=308, redirect_host="b.org")
    row = dict(sample="a.org", project=m, followup=dict(measurement=m, stops=["different_site"]))
    earlier = "2026-11-07T11:00:00Z"
    prior = dict(at=earlier, status=301, redirect_host="b.org")
    targets = {"a.org": {"host": "a.org", "domain": "a.org"}}

    def facts(folder: Path, hosts: Any) -> Any:
        names = {h["host"] for h in hosts}
        assert names == {"a.org", "b.org"}
        return [dict(host=h, version=earlier, category="Q1") for h in names]

    monkeypatch.setattr(audit.profile_wikidata, "evidence_for", facts)
    routes, sites = audit.review([row], targets, archives={"old": {"a.org": {"page": prior}}})
    assert routes["page"]["different_site"] == sites["migration_candidate"] == 1
    assert set(targets) == {"a.org"}
