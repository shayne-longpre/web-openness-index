"""A conclusive refusal is neither a broken crawl nor a rendered page."""

import json
from importlib import import_module
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest


@pytest.fixture
def quality(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1]))
    return import_module("scripts.pilot_quality")


def display() -> ModuleType:
    return import_module("scripts.pilot_scorecard")


def visit(quality: ModuleType, rules: str = "parsed", page: str = "html") -> dict[str, Any]:
    return dict(
        rules_outcome=rules,
        page_outcome=page,
        cells={key: dict(status="unknown") for key in quality.KEYS},
    )


def test_outcomes_partition_the_sample(quality: ModuleType) -> None:
    cases = [
        ("not_attempted", "not_attempted", "unvisited"),
        ("no_receipt", "no_receipt", "no_receipt"),
        ("local_stop", "not_attempted", "local"),
        ("timeout", "not_attempted", "network"),
        ("transport_error", "not_attempted", "network"),
        ("dns_error", "not_attempted", "network"),
        ("refused", "not_attempted", "access"),
        ("challenge", "not_attempted", "access"),
        ("html_instead", "not_attempted", "unclear"),
        ("mislabeled_policy", "not_attempted", "unclear"),
        ("redirect", "not_attempted", "redirect"),
        ("missing", "html", "html"),
        ("empty", "html", "html"),
        ("parsed", "excluded", "policy"),
        ("parsed", "captcha", "access"),
        ("parsed", "authentication_required", "access"),
        ("parsed", "missing", "http"),
        ("parsed", "server_error", "http"),
        ("parsed", "possible_interstitial", "unclear"),
        ("parsed", "redirect", "redirect"),
        ("parsed", "truncated", "local"),
        ("parsed", "timeout", "network"),
    ]
    rows = []
    for rules, page, expected in cases:
        item = visit(quality, rules, page)
        assert quality.result(item) == expected
        rows.append(dict(project=item))
    data = quality.totals(rows)
    assert data["outcomes"].total() == len(cases)
    assert data["counts"]["started"] == len(cases) - 3
    assert data["counts"]["conclusive"] == 9
    assert data["counts"]["clear_stop"] == data["counts"]["clean"] == 7
    assert data["counts"]["complete_render"] == 0
    assert data["gaps"].total() == len(cases) * 37


def test_render_modes_and_quality_are_independent(quality: ModuleType) -> None:
    rows = []
    cases: list[tuple[str, dict[str, Any]]] = [
        ("guarded_chromium", dict(at="time", blocked={"image": 1})),
        (
            "guarded_chromium",
            dict(at="time", incomplete_reasons=["asset_budget"], visible_text_chars=35),
        ),
        ("guarded_chromium", dict(error="navigation_blocked", visible_text_chars=350)),
        ("saved_chromium", dict(at="time", blocked={})),
        ("saved_chromium", dict(script_errors=1, blocked={"script": 1})),
        ("offline_replay", dict(complete=False)),
    ]
    for mode, options in cases:
        page = visit(quality)
        browser = {"mode": mode, "complete": True, **options}
        if mode == "offline_replay":
            rows.append(dict(project=dict(page, browser=browser)))
        else:
            rows.append(dict(project=visit(quality), followup=dict(measurement=page, pair=browser)))
    rows.append(dict(project=visit(quality)))
    data = quality.totals(rows)
    assert data["modes"] == dict(guarded_chromium=3, saved_chromium=2, offline_replay=1, not_run=1)
    assert data["complete"] == dict(guarded_chromium=1, saved_chromium=1)
    assert data["counts"]["fresh_get"] == 2
    assert data["counts"]["complete_render"] == 2
    assert data["counts"]["no_blocked_resources"] == 1
    assert data["counts"]["clean"] == 2
    assert data["render_reasons"] == dict(
        script_error=1, document_failure=1, missing_resource=1, asset_budget=1
    )
    assert display().collection(data) == display().collection(json.loads(json.dumps(data)))
    assert data["counts"]["visible_text"] == 1


def test_clean_collection_is_distinct_from_answer_coverage(quality: ModuleType) -> None:
    complete, partial = visit(quality), visit(quality)
    complete["browser"] = dict(mode="saved_chromium", complete=True)
    partial["browser"] = dict(mode="guarded_chromium", complete=False)
    complete["cells"]["agent.api_operations"] = dict(
        status="not_applicable", reason="no_advertised_description"
    )
    partial["cells"]["human.paywall_detected"] = dict(status="no_evidence")
    refusal = visit(quality, "refused", "not_attempted")
    refusal["cells"]["infrastructure.cdn"] = dict(status="observed")
    timeout = visit(quality, "timeout", "not_attempted")
    rows = [dict(project=v) for v in (complete, partial, refusal, timeout)]
    data = quality.totals(rows)
    c = data["counts"]
    assert c["conclusive"] == 3 and c["clean"] == 2
    assert c["clear_stop"] == 1 and c["complete_render"] == 1
    assert c["all_applicable"] == 0
    assert c["html_measured"] == 1 and c["html_applicable_or_unknown"] == 73
    assert c["measured"] == 2 and c["applicable_or_unknown"] == 147
    assert "2/4 (50.0%)" in display().collection(data)


def test_release_uses_exact_denominators_not_rounded_percentages(quality: ModuleType) -> None:
    data = quality.totals([])
    assert display().release(data).count("No data") == 2
    data["counts"].update({"domains": 1000, "conclusive": 989})
    static = data["html_by_scope"]["Static"]
    static.update({"answered": 11925, "open": 125, "na": 850})
    report = display().release(data)
    assert "98.96%) | 5 more" in report and "98.90%) | 1 more" in report
    static.update({"answered": 5, "open": -5})
    assert "99.00%) | Met" in display().release(data)


def test_paired_comparison_keeps_denials_and_incomplete_pages(quality: ModuleType) -> None:
    def checked(m: dict[str, Any], **pair: Any) -> dict[str, Any]:
        return dict(project=m, followup=dict(measurement=m, trial=True, pair=pair))

    rows = [
        checked(visit(quality, "refused", "not_attempted")),
        checked(visit(quality), error="PilotStopped", complete=False),
        checked(
            visit(quality),
            control={
                "complete": False,
                "prose": "changed",
                "visible_text_chars": 0,
                "served_assets": 1,
            },
            complete=True,
            visible_text_chars=12,
            served_assets=2,
            mode="saved_chromium",
            prose="changed",
        ),
        checked(
            visit(quality),
            control={"complete": True, "visible_text_chars": 80, "served_assets": 4},
            error="navigation_blocked",
        ),
    ]
    data = quality.totals(rows)
    trial = data["trial"]
    assert (trial["selected"], trial["html"], trial["paired"], trial["unpaired"]) == (4, 3, 2, 1)
    assert trial["snapshots"] == trial["text_difference"] == trial["more_files"] == 1
    assert trial["original_assets"] == 1 and trial["expanded_assets"] == 2
    assert not trial["original_complete"]
    assert trial["original_prose"] == 0 and trial["expanded_prose"] == 1
    assert display().release(data) == display().release(json.loads(json.dumps(data)))


def test_what_is_missing_counts_each_site_once(quality: ModuleType) -> None:
    browser = "human.rendered_gates"
    article = "human.article_evidence"
    rows = []
    for gaps in [(browser,), (article,), (browser, article), (browser, article, quality.DNS), ()]:
        page = visit(quality)
        for k, cell in page["cells"].items():
            if k not in gaps:
                cell["status"] = "observed"
            elif k == article:
                cell["reason"] = "no_identifiable_article"
                if browser in gaps:
                    cell["source"] = "work"
        rows.append(dict(project=page))
    counts = quality.totals(rows)["counts"]
    assert counts["only_browser"] == counts["only_work"] == counts["browser_and_work"] == 1
    assert counts["unscoped_home"] == 1 and counts["unscoped_work"] == 2
    assert counts["all_applicable"] == 1


def test_unpaired_reader_pages_are_not_site_denials(quality: ModuleType) -> None:
    rows = []
    for pair in [
        {"error": "navigation_blocked"},
        {"desktop": {"error": "navigation_blocked"}},
        {"error": "TimeoutError"},
        None,
    ]:
        m = visit(quality)
        rows.append(dict(project=m, followup=dict(measurement=m, pair=pair, reader_run=True)))
    data = quality.totals(rows)
    assert data["outcomes"] == {"html": 4}
    reader = data["reader"]
    assert reader["navigation_stop"] == 2
    assert reader["browser_failure"] == reader["no_second_view"] == 1
    assert not reader["matched"]


def test_reader_differences_are_not_promoted_to_a_complete_render(quality: ModuleType) -> None:
    m = visit(quality)
    desktop = dict(
        sha256="same",
        visible_text_chars=12,
        visible={"paywall": True},
        webmcp={"supported": False},
        agent={"paragraphs": 1},
        blocked={"script": 1},
        served_assets=2,
        complete=False,
        same_text=False,
        settled=True,
    )
    pair = dict(sha256="same", visible_text_chars=12, visible={"paywall": False}, desktop=desktop)
    pair.update(served_assets=1, agent={"paragraphs": 1})
    row = dict(project=m, followup=dict(measurement=m, pair=pair, reader_run=True))
    data = quality.totals([row])
    reader = data["reader"]
    assert reader["matched"] == reader["comparable"] == reader["gates_differ"] == 1
    assert reader["identical"] == reader["complete"] == reader["tools_supported"] == 0
    assert reader["different_assets"] == reader["blocked_script"] == 1
    assert not reader["matching_prose_views"]
    assert data["counts"]["complete_render"] == 0
    assert "0/1 (0.0%)" in display().browsers(data, None)
    desktop["sha256"] = "another"
    with pytest.raises(ValueError, match="identical HTML"):
        quality.totals([row])


def test_declaration_replay_cannot_replace_another_visit(quality: ModuleType) -> None:
    identity = dict(host="example.org", at="2026-12-20", html_sha256="page-one")
    base = {**visit(quality), **identity}
    replay = dict(**identity, cells={"legal.license": {"status": "no_evidence"}})
    row = dict(project=base, declaration_replay=replay)
    assert quality.totals([row])["counts"]["measured"] == 1
    with pytest.raises(ValueError, match="mismatched declaration"):
        quality.totals([dict(row, followup=dict(measurement=base))])
    with pytest.raises(ValueError, match="mismatched declaration"):
        quality.totals([dict(row, declaration_replay=dict(replay, html_sha256="page-two"))])
    assert base["cells"]["legal.license"]["status"] == "unknown"


def test_no_splicing_answers_or_inventing_nonapplicability(quality: ModuleType) -> None:
    base = visit(quality)
    for cell in base["cells"].values():
        cell["status"] = "observed"
    current = visit(quality)
    for cell in current["cells"].values():
        cell["status"] = "no_evidence"
    item = dict(project=base, followup=dict(measurement=current))
    current["cells"][quality.DNS] = dict(status="not_attempted")
    key = "agent.api_operations"
    for status in ("unknown", "partial", "restricted", "not_attempted", "error", "not_applicable"):
        current["cells"][key] = dict(status=status)
        data = quality.totals([item])
        assert data["counts"]["observed"] == 1  # The separate DNS lookup is retained.
        assert data["counts"]["no_evidence"] == 35
        assert data["counts"]["applicable_or_unknown"] == 37
        assert data["counts"]["all_applicable"] == 0
    current["cells"][key]["reason"] = "no_advertised_description"
    data = quality.totals([item])
    assert data["counts"]["applicable_or_unknown"] == 36
    assert data["counts"]["all_applicable"] == 1
    assert data["counts"]["all_measured"] == 0
    assert quality.totals([dict(project=base)])["counts"]["all_measured"] == 1
    base["cells"][quality.DNS] = dict(status="not_attempted")
    assert quality.totals([item])["counts"]["all_applicable"] == 0
    dns = {"cells": {quality.DNS: dict(status="no_evidence")}}
    assert quality.totals([dict(item, public_dns=dns)])["counts"]["all_applicable"] == 1
    current["cells"].pop(key)
    with pytest.raises(ValueError, match="matrix"):
        quality.totals([item])


def test_missing_browser_denominator_is_not_zero_percent(quality: ModuleType) -> None:
    text = display().collection(quality.totals([]))
    assert "—" in text and "0.0%" not in text


def test_static_is_not_rendered_or_applicable_by_default(quality: ModuleType) -> None:
    assert len(quality.STATIC) == 30
    page = visit(quality)
    for key in quality.STATIC:
        page["cells"][key] = dict(status="no_evidence")
    page["cells"]["agent.api_operations"] = dict(
        status="not_applicable", reason="no_advertised_description"
    )
    page["cells"]["crawler.browser_http_difference"]["reason"] = "no_comparable_paragraphs"
    data = quality.totals([dict(project=page), dict(project=visit(quality, "missing", "refused"))])
    assert data["counts"]["static_complete"] == 1
    assert data["counts"]["complete_render"] == 0
    assert data["counts"]["html_with_na"] == 1
    assert data["html_by_scope"] == {
        "Static": {"answered": 29, "na": 1},
        "Browser": {"open": 4},
        "Work or link": {"open": 2},
        "Public DNS": {"open": 1},
    }
    assert "| Static (30) | 29/29 (100.0%) | 0 | 1 |" in display().collection(data)
    assert all(sum(counts.values()) == 2 for counts in data["by_check"].values())
    assert data["by_check"]["agent.api_operations"] == {"na": 1, "open": 1}
    page["cells"]["human.login_required"] = dict(status="partial")
    assert not quality.totals([dict(project=page)])["counts"]["static_complete"]


def test_fresh_and_saved_paragraph_comparisons_stay_separate(quality: ModuleType) -> None:
    update = import_module("scripts.pilot_update")
    page = dict(visit(quality), review="eligible", outcome="html")
    rows = []
    for mode, prose in [
        ("guarded_chromium", "unchanged"),
        ("guarded_chromium", None),
        ("saved_chromium", "changed"),
    ]:
        pair = dict(
            mode=mode,
            at="time",
            same_body=False,
            agent=dict(paragraphs=1, search=0, ask=0, forms=0),
            complete=mode == "guarded_chromium",
            blocked={},
            script_errors=0,
            asset_requests=0,
            webmcp=dict(registered=[]),
            visible={},
            prose="changed",  # Crawler vs. render, not browser source vs. render.
            browser_prose=prose,
        )
        rows.append(
            dict(
                project=page,
                followup=dict(group="comparison", measurement=page, pair=pair),
                ever_measured=[],
                coverage=dict(any_dated=0),
            )
        )
    data = update.totals(rows)
    report = update.markdown(data)
    assert report == update.markdown(json.loads(json.dumps(data)))
    assert "2 independent browser snapshots" in report
    assert "0 of 1 comparable fresh pages and 1 of 1 comparable saved pages" in report
    assert "Partial comparisons: 1." in report
