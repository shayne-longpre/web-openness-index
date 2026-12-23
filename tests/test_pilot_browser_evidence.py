"""Adversarial controls for browser scoring. No browser or network required."""

import json
from importlib import import_module
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

STATIC = dict(
    webmcp_forms=0,
    webmcp_autosubmit=0,
    webmcp_reference=False,
    html_incomplete=False,
    form_capabilities={},
)
PAGE = dict(host="example.org", at="2026-12-20T12:00:00Z", html_sha256="original")
EMPTY = dict(login=False, paywall=False, cookie_wall=False, captcha=False)
ZERO = dict(supported=True, complete=True, registered=0)
TOOL = dict(supported=True, complete=False, registered=1, capabilities={"ask": 1})


@pytest.fixture
def pilot(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1]))
    return import_module("scripts.pilot_indicators")


def cells(pilot: ModuleType, **view: Any) -> dict[str, Any]:
    result: dict[str, Any] = {}
    pilot.add_browser(result, STATIC, {"complete": True, "visible": EMPTY, "webmcp": ZERO, **view})
    return result


def row_for(pilot: ModuleType, sample: str = "example.org", **view: Any) -> dict[str, Any]:
    pair = dict(
        mode="saved_chromium",
        crawler_at=PAGE["at"],
        crawler_sha256=PAGE["html_sha256"],
        sha256=PAGE["html_sha256"],
        visible_text_chars=120,
        **view,
    )
    visit = dict(**PAGE, page_outcome="html", cells=cells(pilot, **pair))
    return {"sample": sample, "project": {}, "followup": {"measurement": visit, "pair": pair}}


@pytest.mark.parametrize(
    "failure",
    [
        {"script_errors": 1},
        {"blocked": {"stylesheet": 1}},
        {"incomplete_reasons": ["pending"]},
        {"settled": False},
        {"complete": False},
    ],
)
def test_stale_success_flag_cannot_prove_a_negative(
    pilot: ModuleType, failure: dict[str, Any]
) -> None:
    e = pilot.evidence
    reset = cells(pilot, **failure)
    for check in (e.RUNTIME, e.INTENTS, e.GATES):
        assert reset[check]["status"] == "unknown"
    present = cells(pilot, visible={"login": True}, webmcp=TOOL, **failure)
    assert present[e.GATES]["status"] == "partial"
    assert present[e.RUNTIME]["value"]["registered"] == 1
    assert not present[e.RUNTIME]["value"]["complete"]


@pytest.mark.parametrize(
    "bad",
    [
        {"supported": False},
        {"registered": True},
        {"registered": -1},
        {"registered": "1"},
        {"scripted": 2},
        {"scripted": 0, "declarative": 0},
        {"read_only": -1},
    ],
)
def test_impossible_inventory_cannot_leak_counts_or_intents(
    pilot: ModuleType, bad: dict[str, Any]
) -> None:
    e = pilot.evidence
    result = cells(pilot, webmcp={**TOOL, **bad})
    assert result[e.RUNTIME]["status"] == result[e.INTENTS]["status"] == "unknown"


def test_keep_only_valid_aggregates_and_independent_static_evidence(pilot: ModuleType) -> None:
    e = pilot.evidence
    for cues in [{"ask": True}, {"ask": 2}, {"private-name": 1}]:
        result = cells(pilot, webmcp={**TOOL, "capabilities": cues, "name": "private-name"})
        assert result[e.INTENTS]["status"] == "unknown"
        assert result[e.RUNTIME]["value"] == {"registered": 1, "supported": True, "complete": False}
    failed = {"error": "navigation_blocked", "webmcp": TOOL}
    assert cells(pilot, **failed)[e.INTENTS]["status"] == "unknown"
    pilot.add_browser(
        result, {**STATIC, "webmcp_forms": 1, "form_capabilities": {"search": 1}}, failed
    )
    assert result[e.INTENTS]["value"] == {"forms": {"search": 1}, "registered": None}
    assert result[e.RUNTIME]["status"] == "error"


def test_missing_marker_inventory_is_not_a_negative(pilot: ModuleType) -> None:
    e = pilot.evidence
    for visible in [{}, {"login": False}, {"paywall": "false"}, {"private-name": True}]:
        assert cells(pilot, visible=visible)[e.GATES]["status"] == "unknown"
    result = cells(pilot, visible={"login": True, "private-name": True})
    assert result[e.GATES]["value"] == ["login"]
    assert cells(pilot, blocked={"image": 2})[e.GATES] == {"status": "no_evidence"}
    partial = row_for(pilot, complete=True, visible={"login": True})
    assert e.assess(partial)[e.GATES] == "witnessed"


def test_inconsistent_zero_and_interstitial_cannot_be_clean_controls(pilot: ModuleType) -> None:
    e = pilot.evidence
    broken = cells(pilot, webmcp={**ZERO, "capabilities": {"ask": 1}})
    assert broken[e.RUNTIME]["status"] == broken[e.INTENTS]["status"] == "unknown"
    blocked = row_for(
        pilot,
        complete=True,
        outcome="possible_interstitial",
        webmcp=TOOL,
        visible={**EMPTY, "captcha": True},
        region="article",
        prose="changed",
    )
    assert set(e.assess(blocked).values()) == {"unknown"}


def test_changed_server_response_is_not_a_javascript_change(pilot: ModuleType) -> None:
    e = pilot.evidence
    fresh = dict(mode="guarded_chromium", region="article", prose="changed")
    missing: list[dict[str, Any]] = [
        {},
        {"browser_prose": None},
        {"browser_region": "sidebar", "browser_prose": "changed"},
    ]
    for extra in missing:
        assert cells(pilot, **fresh, **extra)[e.PROSE]["status"] == "unknown"
    result = cells(pilot, **fresh, browser_region="main", browser_prose="unchanged")
    assert result[e.PROSE]["value"] == dict(
        mode="guarded_chromium", region="main", prose="unchanged"
    )
    assert cells(pilot, **fresh, same_body=True)[e.PROSE]["value"]["prose"] == "changed"


def test_require_same_input_and_a_second_settled_observation_of_each_cue(pilot: ModuleType) -> None:
    e = pilot.evidence
    cues: dict[str, Any] = dict(
        visible={"login": True}, region="article", prose="changed", webmcp=TOOL
    )
    row = row_for(pilot, complete=False, **cues)
    reference = dict(
        **PAGE,
        **cues,
        visible_text_chars=120,
        settled=True,
        active_missing=False,
        script_errors=0,
        controls_checked=True,
        paragraphs_laid_out=True,
    )
    assert set(e.assess(row).values()) == {"witnessed"}
    assert set(e.assess(row, reference).values()) == {"corroborated"}
    for change in ({"active_missing": True}, {"script_errors": 1}, {"controls_checked": False}):
        assert e.assess(row, reference | change)[e.GATES] == "witnessed"
    for key in PAGE:
        with pytest.raises(ValueError, match="different page"):
            e.assess(row, {**reference, key: "unrelated"})
    for key, value in [("settled", False), ("error", "timeout")]:
        assert set(e.assess(row, {**reference, key: value}).values()) == {"witnessed"}
    for key, value in [
        ("prose", "unchanged"),
        ("region", "main"),
        ("visible_text_chars", 0),
        ("paragraphs_laid_out", False),
        ("script_errors", 1),
    ]:
        assert e.assess(row, {**reference, key: value})[e.PROSE] == "witnessed"
    result = e.assess(
        row, {**reference, "visible": EMPTY, "webmcp": {**TOOL, "capabilities": {"read": 1}}}
    )
    assert result[e.GATES] == result[e.INTENTS] == "witnessed"
    assert result[e.PROSE] == result[e.RUNTIME] == "corroborated"


def test_never_promote_partial_negatives_or_join_an_unrelated_visit(pilot: ModuleType) -> None:
    e = pilot.evidence
    desktop = dict(sha256="original", settled=True, visible=EMPTY, webmcp=ZERO)
    row = row_for(pilot, complete=False, visible=EMPTY, webmcp=ZERO, desktop=desktop)
    assert set(e.assess(row).values()) == {"unknown"}
    pair = row["followup"]["pair"]
    pair.update(visible={"login": True}, desktop={**desktop, "visible": {"login": True}})
    assert e.assess(row)[e.GATES] == "witnessed"
    pair["desktop"].update(complete=True, controls_checked=True)
    assert e.assess(row)[e.GATES] == "corroborated"
    pair["desktop"]["sha256"] = "other"
    assert e.assess(row)[e.GATES] == "witnessed"
    pair["crawler_at"] = "stale"
    with pytest.raises(ValueError, match="mismatched"):
        e.assess(row)
    del pair["crawler_at"], pair["crawler_sha256"]
    assert set(e.assess(row).values()) == {"unknown"}


def test_offline_evidence_summary_counts_sites_once_and_never_rewrites_cells(
    pilot: ModuleType,
) -> None:
    e = pilot.evidence
    offline = row_for(pilot, complete=False, visible={"login": True}, webmcp=TOOL)
    visit = offline.pop("followup")["measurement"]
    visit["browser"] = {"mode": "offline_replay", "complete": False}
    offline["project"] = visit
    ref = dict(**PAGE, settled=True, complete=True, controls_checked=True, visible={"login": True})
    full = row_for(pilot, "full", complete=True, visible=EMPTY, webmcp=ZERO)
    blank = row_for(pilot, "partial", complete=False, visible=EMPTY, webmcp=ZERO)
    denied = {"sample": "denied", "project": {"page_outcome": "excluded"}}
    stats = e.summary([offline, full, blank, denied], {"example.org": ref})
    assert stats["sites"] == dict(
        html=3, any=2, complete=1, corroborated=1, witnessed=1, corroborated_or_complete=2
    )
    assert stats["depth"] == {0: 1, 1: 0, 2: 1, 3: 1, 4: 0}
    assert stats["by_check"][e.INTENTS]["not_applicable"] == 1
    assert visit["cells"][e.GATES]["status"] == "partial"
    with pytest.raises(ValueError, match="duplicate"):
        e.summary([full, full])


def test_scorecard_counts_each_grade_once_and_discloses_missing_files(pilot: ModuleType) -> None:
    e = pilot.evidence
    display = import_module("scripts.pilot_experiments")
    row = row_for(pilot, complete=False, region="main", prose="unchanged")
    ref = dict(
        **PAGE,
        region="main",
        prose="unchanged",
        active_missing=True,
        visible_text_chars=90,
        settled=True,
        paragraphs_laid_out=True,
    )
    stats = e.summary([row], {"example.org": ref})
    stats.update(eligible_views=2, matched_views=1, prior_sites=e.summary([row])["sites"])
    output = display.confidence(json.loads(json.dumps(stats)))
    assert "1 stable views from 2 eligible" in output
    assert "1 unchanged, 0 changed" in output and "active files on 1" in output
    stats["by_check"][e.PROSE]["unknown"] += 1
    with pytest.raises(ValueError, match="partition"):
        display.confidence(stats)


def test_only_same_visit_without_assets_can_be_corroborated(
    pilot: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    recheck = import_module("scripts.pilot_corroboration")
    row = row_for(pilot, complete=False, region="article", prose="unchanged")
    v = row.pop("followup")["measurement"]
    row["project"] = v
    row["domain"] = v["domain"] = v["sample"] = row["sample"]
    v.update(
        rules_outcome="parsed",
        source="crux-wave-1",
        browser={"mode": "offline_replay", "cached_assets": 0},
    )
    t = dict(
        host=row["sample"], domain=row["domain"], url="https://example.org/", stratum_upper=1000
    )
    selected = recheck.candidates([row], [t])
    assert len(selected) == 1
    path = tmp_path / "views.json"
    monkeypatch.setattr(recheck, "OUT", path)
    record = dict(snapshot=recheck.benchmark.fingerprint(selected), views={row["sample"]: PAGE})
    path.write_text(json.dumps(record))
    assert recheck.load(selected) == record["views"]
    v.update(page_outcome="html_challenge", stop_evidence=dict(previous="html"))
    assert recheck.load(recheck.candidates([row], [t])) == record["views"]
    assert v["page_outcome"] == "html_challenge"
    v["page_outcome"] = "html"
    del v["stop_evidence"]
    path.write_text(json.dumps(record | {"views": {"other.org": PAGE}}))
    with pytest.raises(ValueError, match="unknown"):
        recheck.load(selected)
    v["html_sha256"] = "different"
    assert recheck.load(selected) == {}
    v["browser"]["cached_assets"] = 1
    assert not recheck.candidates([row], [t])
    v["browser"]["cached_assets"] = 0
    assert not recheck.candidates([row | {"followup": {}}], [t])
    with pytest.raises(ValueError, match="panel order"):
        recheck.candidates([row], [t | {"domain": "other.org"}])


def test_corroboration_requires_verified_control_on_the_same_tool_visit(
    pilot: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    tool = import_module("scripts.pilot_tool_replay")
    e = pilot.evidence
    row = row_for(pilot, complete=False, webmcp=TOOL)
    visit = row.pop("followup")["measurement"]
    visit.update(source="crux-wave-1", browser={"mode": "offline_replay", "cached_assets": 1})
    row["project"] = visit
    path = tmp_path / "tools.json"
    monkeypatch.setattr(tool, "OUT", path)
    monkeypatch.setattr(tool.cues, "LARGE", tmp_path / "none.json")
    assert tool.summary([row], {})["sites"]["witnessed"] == 1
    view = dict(
        **PAGE,
        registered=1,
        capabilities={"ask": 1},
        adapter="a" * 64,
        withheld=0,
        served_assets=1,
        active_missing=True,
    )

    def grades(**update: Any) -> Any:
        data = {"cohort": tool.ref.COHORT, "views": {row["sample"]: view | update}}
        path.write_text(json.dumps(data))
        return tool.summary([row], {})["by_check"]

    assert grades()[e.RUNTIME]["corroborated"] == grades()[e.INTENTS]["corroborated"] == 1
    assert grades(registered=2, capabilities={"ask": 2})[e.RUNTIME]["witnessed"] == 1
    assert grades(capabilities={"read": 1})[e.INTENTS]["witnessed"] == 1
    assert grades(withheld=1)[e.RUNTIME]["witnessed"] == 1
    assert grades(html_sha256="wrong")[e.RUNTIME]["witnessed"] == 1
    for bad in (
        dict(withheld=False),
        dict(served_assets=0),
        dict(adapter=None),
        dict(registered=True),
    ):
        with pytest.raises(ValueError, match="invalid tool comparison"):
            grades(**bad)


def test_large_pages_cannot_change_direct_cells_or_promote_unrelated_clues(
    pilot: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cues = import_module("scripts.pilot_corroboration")
    path = tmp_path / "large.json"
    monkeypatch.setattr(cues, "LARGE", path)
    row = row_for(pilot, complete=False)
    v = row.pop("followup")["measurement"]
    v.update(source="crux-wave-1", browser={"mode": "offline_replay", "cached_assets": 0})
    e = pilot.evidence
    v["cells"][e.PROSE] = {"status": "unknown", "reason": "no_comparable_paragraphs"}
    row["project"] = v
    before = json.dumps(row)
    actual = dict(region="main", prose="unchanged", visible_text_chars=20, script_errors=0)
    other = dict(**actual, paragraphs_laid_out=True, active_missing=True, settled=True, webmcp=TOOL)

    def match(primary: Any, secondary: Any, **identity: str) -> Any:
        data = dict(**PAGE, actual=primary, other=secondary) | identity
        path.write_text(json.dumps({"views": {row["sample"]: data}}))
        return cues.with_large_pages([row], {})

    refs, counts = match(actual, other)
    assert counts == {"eligible": 1, "paired": 1, "corroborated": 1}
    assert e.assess(row, refs[row["sample"]])[e.PROSE] == "corroborated"
    assert "webmcp" not in refs[row["sample"]]
    for change in (dict(script_errors=1), dict(paragraphs_laid_out=False), dict(prose="changed")):
        assert match(actual, other | change)[0] == {}
    assert not match(actual | {"script_errors": 1}, other)[0]
    assert not match(actual, other, at="another day")[0]
    assert json.dumps(row) == before


def test_paired_prose_needs_stable_equal_text_and_clean_scripts(pilot: ModuleType) -> None:
    e = pilot.evidence
    state: dict[str, Any] = dict(region="article", prose="unchanged", complete=False, settled=True)
    second = dict(
        **state, sha256="original", same_text=True, visible_text_chars=12, paragraphs_laid_out=True
    )
    row = row_for(pilot, **state, desktop=second)
    assert e.assess(row)[e.PROSE] == "corroborated"
    pair = row["followup"]["pair"]
    for subject, key, value in (
        (pair, "settled", False),
        (pair, "script_errors", 1),
        (second, "same_text", False),
        (second, "script_errors", 1),
        (second, "paragraphs_laid_out", False),
    ):
        old = subject.get(key)
        subject[key] = value
        assert e.assess(row)[e.PROSE] == "witnessed"
        subject[key] = old
    del second["same_text"]
    assert e.assess(row)[e.PROSE] == "witnessed"
