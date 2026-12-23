"""Contract and opt-in offline Chromium coverage for the public Access Atlas."""

import json
import os
import re
from html.parser import HTMLParser
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
PAGE = ROOT / "docs/access-atlas.html"


class _DataScript(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.inside = False
        self.chunks: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "script":
            self.inside = dict(attrs).get("id") == "atlas-data"

    def handle_endtag(self, tag: str) -> None:
        if tag == "script":
            self.inside = False

    def handle_data(self, data: str) -> None:
        if self.inside:
            self.chunks.append(data)


def test_atlas_data_covers_registry_and_preserves_missing_policy() -> None:
    script = _DataScript()
    script.feed(PAGE.read_text())
    data = json.loads("".join(script.chunks))
    pilot = data["pilot"]
    assert pilot == json.loads((ROOT / "validation/atlas-pilot.json").read_text())
    assert len({r["key"] for r in pilot["indicators"]}) == 37
    assert sum(pilot["outcomes"].values()) == pilot["groups"]["panel"]["sites"] == 1000
    assert sum(pilot["reasons"].values()) == 1000 - pilot["outcomes"]["html"]
    for group in pilot["rules"]["counts"].values():
        assert sum(group.values()) == pilot["rules"]["sites"]
    for scope, cohort in pilot["groups"].items():
        for row in pilot["indicators"]:
            counts = row["coverage"][scope]
            assert 0 <= counts["answered"] <= cohort["sites"] - counts["na"] <= cohort["sites"]
    registry = json.loads((ROOT / "docs/signal-guide.json").read_text())["fields"]
    assert {f["key"] for f in data["fields"]} == set(registry)
    assert len(data["fields"]) == len(registry)
    assert {row["tier"] for row in data["people"]} == {"Open", "Free account", "Paid membership"}
    policies = {r["case"]: r for r in data["bots"]}
    assert policies["akamai-site"]["values"] is None
    assert policies["akamai-site"]["neutral"] is None
    assert policies["linkedin-rules"]["values"]["gptbot"] is False
    assert policies["linkedin-rules"]["values"]["oai-searchbot"] is True
    assert all(s["report"].startswith("https://") for f in data["fields"] for s in f["samples"])
    fields = {row["key"]: row for row in data["fields"]}
    assert "8 of 10 priority measures are Ready" in PAGE.read_text()
    assert fields["crawler.browser_http_difference"]["status"] == "Ready"
    assert any(
        s["case"] == "edpuzzle.com"
        and s["result"] == "mismatch"
        and s["report"].endswith("policy-transfer-reserve-audit.json")
        for s in fields["legal.ai_restrictions"]["samples"]
    )
    assert "8 of 17 restrictions matched" in PAGE.read_text()
    assert "5 of 13 restrictions matched" in PAGE.read_text()
    for field, case, result in (
        ("scraping", "apnews.com", "mismatch"),
        ("ai", "foxnews.com", "match"),
        ("ai", "rawstory.com", "not comparable"),
    ):
        assert any(
            s["case"] == case and s["result"] == result and "archive text" in s["evidence"]
            for s in fields[f"legal.{field}_restrictions"]["samples"]
        )
    paywall = fields["human.paywall_detected"]["samples"]
    assert {
        (s["case"], s["outcome"], s["result"])
        for s in paywall
        if s["report"].endswith("/results-operator-evidence-followup-live.json")
    } == {
        ("stratechery-paid-update", "no_evidence", "mismatch"),
        ("stratechery-free-article", "no_evidence", "match"),
    }
    prose = fields["crawler.browser_http_difference"]["samples"]
    assert any(
        s["case"] == "mchorse-hidden-section"
        and (s["mode"], s["result"], s["value"]) == ("live_capture", "match", "true")
        for s in prose
    )
    assert {(s["path"], s["value"]) for s in prose if s["case"] == "hackdown-welcome"} == {
        ("main_paragraphs_changed", "true"),
        ("article_paragraphs_changed", "Unknown"),
    }
    assert any(
        s["case"] == "ncase-autumn-polarization" and s["result"] == "mismatch" for s in prose
    )
    assert any(
        r["case"] == "northern-miner-limit"
        and r["mode"] == "offline_http_replay"
        and "exhausted-meter-paid-offer" in r["value"]
        and r["result"] == "match"
        for r in paywall
    )
    assert any(
        r["case"] == "bookseller-limit-faq"
        and r["mode"] == "live_capture"
        and r["outcome"] == "no_evidence"
        for r in paywall
    )
    assert any(r["case"] == "nano-bread" and "single-purchase" in r["value"] for r in paywall)
    assert any(r["case"] == "record-article" and r["result"] == "mismatch" for r in paywall)
    assert any(r["case"] == "sealed-library" and r["result"] == "unavailable" for r in paywall)
    assert any(
        r["case"] == "conde" and r["result"] == "mismatch" and "Held-out" in r["evidence"]
        for r in fields["legal.ai_restrictions"]["samples"]
    )
    assert any(
        r["case"] == "sparknotes" and r["result"] == "not comparable"
        for r in fields["legal.scraping_restrictions"]["samples"]
    )
    assert all(len(f["readings"]) == 2 for f in fields.values())
    assert [r["outcome"] for r in fields["metadata.feeds"]["readings"]] == [
        "no_evidence",
        "observed",
    ]
    assert all(
        r["outcome"] == "skipped" for r in fields["preservation.archive_coverage"]["readings"]
    )


@pytest.mark.skipif(os.getenv("WOI_BROWSER_TESTS") != "1", reason="opt-in offline Chromium")
@pytest.mark.parametrize("width", [1440, 390])
def test_atlas_controls_and_offline_layout(width: int) -> None:
    from playwright.sync_api import sync_playwright

    guide = json.loads((ROOT / "docs/signal-guide.json").read_text())["fields"]
    registry = (ROOT / "docs/signals.md").read_text()
    ready = set(re.findall(r"^\| `([^`]+)` \|.*\| Ready \|$", registry, re.MULTILINE))
    expected = {key for key in ready if "ai-training" in guide[key]["access"]}
    errors: list[str] = []
    requests: list[str] = []
    with sync_playwright() as runtime:
        browser = runtime.chromium.launch()
        context = browser.new_context(offline=True, viewport={"width": width, "height": 900})
        page = context.new_page()
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.on("request", lambda r: requests.append(r.url))
        # No server, browser visit to a publisher, or network even for the main document.
        page.set_content(PAGE.read_text())

        def view(name: str) -> None:
            page.locator(f'nav a[href="#{name}"]:visible').first.click()
            page.locator(f'nav a[href="#{name}"][aria-current="page"]:visible').first.wait_for(
                timeout=3000
            )
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")

        assert page.locator("#pilot").is_visible()
        rows = page.locator("#pilot-rows .pilot-row")
        assert rows.count() == 37
        assert page.locator("#outcome-map i").count() == 1000
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        page.locator("#outcome-reasons").locator("..").locator("summary").click()
        assert "redirects" in page.locator("#outcome-reasons").inner_text()
        page.locator(".pilot-jumps a[href='#pilot-browser']").click()
        assert page.locator("#pilot-browser").is_visible()
        browser_detail = page.locator("#browser-detail").inner_text()
        counts = page.locator("#browser-key strong").all_text_contents()
        assert (
            len(counts) == 4
            and sum(int(n.replace(",", "")) for n in counts)
            == json.loads((ROOT / "validation/atlas-pilot.json").read_text())["outcomes"]["html"]
        )
        assert "registrations" in browser_detail
        assert "First screen." in browser_detail and "distinct sites" in browser_detail
        view("pilot")
        modes = page.locator("#pilot-modes")
        modes.get_by_text("Every site", exact=True).click()
        pilot = json.loads((ROOT / "validation/atlas-pilot.json").read_text())
        for scope in ("usable", "fixed", "panel"):
            page.locator("#pilot-scope").select_option(scope)
            size = pilot["groups"][scope]["sites"]
            complete = {
                r["key"] for r in pilot["indicators"] if r["coverage"][scope]["answered"] == size
            }
            assert set(rows.evaluate_all("xs => xs.map(r => r.dataset.key)")) == complete
            assert f"{len(complete)} of 37" in page.locator("#pilot-current").inner_text()
        page.locator("#pilot-scope").select_option("usable")
        modes.get_by_text("Core", exact=True).click()
        assert rows.count() == 10
        page.locator("#pilot-search").fill("human.paywall_detected")
        assert rows.count() == 1
        rows.locator("summary").click()
        assert "Possible answers:" in rows.inner_text()
        assert rows.locator(".pilot-status").is_visible()
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        view("compare")
        assert page.locator("#page-grid tbody tr").count() == 7
        assert "The GTM Directory" in page.locator("#page-detail").inner_text()
        page.locator("#page-grid [data-case=new-scientist-paid] button").click()
        assert "8 of 10" in page.locator("#page-detail").inner_text()
        page.locator("#page-detail summary").click()
        assert "isAccessibleForFree=false" in page.locator("#page-detail").inner_text()
        for cohort, count in (("restricted", 4), ("controls", 5), ("all", 30)):
            page.locator("#page-cohort").select_option(cohort)
            assert page.locator("#page-grid tbody tr").count() == count
        assert page.locator("#page-grid [data-case=http-auth]").inner_text().find("Sign-in") >= 0
        view("first-release")
        assert page.locator("#release-total").inner_text() == "First release: 20 of 20 Ready"
        assert page.locator("#questions .question").count() == 8
        assert page.locator("#questions .question details").count() == 20
        page.locator("#questions .question > summary").first.click()
        page.locator("#questions .question details summary").first.click()
        page.locator("#questions .field-content").first.wait_for()
        assert "disagreed" in page.locator("#questions .field-content").first.inner_text()
        view("evidence")
        visible = page.locator("#field-list .signal-row:not([hidden])")
        assert set(visible.evaluate_all("rows => rows.map(r => r.dataset.key)")) == set(guide)
        sections = page.locator(".guide-section:not([hidden])")
        jumps = page.locator("#guide-jumps a:not([hidden])")
        names = sections.locator("h3").all_text_contents()
        assert (
            names
            == jumps.all_text_contents()
            == [
                "Human Access",
                "Crawler Access",
                "Agent & Machine Access",
                "Policy & Reuse",
                "Preservation",
                "Technical Context",
            ]
        )
        totals = sections.locator(".guide-score").all_text_contents()
        counted = 0
        for section, jump in zip(sections.all(), jumps.all(), strict=True):
            assert jump.get_attribute("href") == "#" + str(section.get_attribute("id"))
            assert section.get_by_role("columnheader").all_text_contents() == [
                "Subcategory",
                "Importance",
                "Openness question",
                "Possible answers",
                "Status",
            ]
            states = section.locator(".signal-row .badge").all_text_contents()
            total, nready = len(states) - states.count("Alias"), states.count("Ready")
            counted += total
            score = section.locator(".guide-score")
            assert (
                score.locator("strong").inner_text()
                == f"{int(100 * nready / total + 0.5)}% complete"
            )
            assert score.locator("span").inner_text() == f"{nready} of {total} Ready"
        assert counted == 118
        assert (
            page.locator("#guide-total").inner_text() == "50% complete · 59 of 118 measures Ready"
        )
        view("checks")
        assert visible.count() == 20
        assert visible.first.get_attribute("data-key") == "human.paywall_detected"
        assert visible.locator(".v1").count() == 20
        assert sections.count() == jumps.count() == 4
        assert sections.locator(".guide-score span").all_text_contents() == [
            "6 of 6 Ready",
            "7 of 7 Ready",
            "6 of 6 Ready",
            "1 of 1 Ready",
        ]
        page.locator("#field-status").select_option("Ready")
        assert visible.count() == 20
        view("latest-checks")
        assert visible.count() == 5
        assert set(visible.locator(".badge").all_text_contents()) == {"Ready"}
        for question in visible.get_by_role("button").all():
            detail = page.locator("#" + str(question.get_attribute("aria-controls")))
            assert detail.locator("h4").count() == 0
            question.click()
            assert "Latest check:" in detail.inner_text()
            evidence = detail.get_by_role("link", name="See examples and limits")
            assert "/docs/" in str(evidence.get_attribute("href"))
            question.click()
        view("evidence")
        assert visible.count() == len(guide)
        view("compare")
        view("rules")
        assert page.locator("#rank-chart button").count() == 29
        assert "24 of 29" in page.locator("#rank-summary").inner_text()
        page.locator("#rank-band").select_option("2")
        assert "7 of 12" in page.locator("#rank-summary").inner_text()
        page.locator("#rank-chart button:has(.unknown)").first.click()
        assert "unknown" in page.locator("#rank-detail").inner_text()
        panel_rows = page.locator("#purpose-examples tbody tr")
        assert panel_rows.count() == 12
        assert (
            panel_rows.filter(has_text="daringfireball.net").locator("td").nth(2).inner_text()
            == "1 of 3"
        )
        assert (
            panel_rows.filter(has_text="akamai.com").locator("td").all_text_contents()[:4]
            == ["Unknown"] * 4
        )
        calendar = panel_rows.filter(has_text="calendar.google.com")
        assert calendar.locator("td").first.inner_text() == "2 of 2"
        page.locator("#which-path").select_option("root")
        assert calendar.locator("td").first.inner_text() == "0 of 2"
        assert (
            panel_rows.filter(has_text="akamai.com").locator("td").first.inner_text() == "Unknown"
        )
        page.locator("#panel-names summary").click()
        assert "perplexity-user" in page.locator("#panel-names").inner_text()
        view("lead")
        assert page.get_by_role("heading", name="Three pages loaded.", exact=False).is_visible()
        assert page.locator("#publisher-cases article").count() == 3
        plans = page.locator("#documented-offers tr")
        assert plans.count() == 6
        paid_and_free = plans.filter(has=page.get_by_role("link", name="Stratechery", exact=True))
        assert "Free option · Paid subscription" in paid_and_free.inner_text()
        assert plans.get_by_role("link").count() == plans.count()
        view("machines")
        assert page.locator("#machine-chart strong").all_text_contents() == [
            "10 of 14",
            "4 of 14",
            "3 of 14",
        ]
        page.locator("#machine-chart summary").nth(1).click()
        assert "socionet.cz" in page.locator("#machine-chart").inner_text()
        assert "newsweek.com" in page.locator("#gateways").inner_text()
        assert "2 of 4" in str(page.locator("#api-total").text_content())
        view("progress")
        page.locator("#history > summary").click()
        assert (
            page.get_by_role("region", name="Six priority measures in focus")
            .locator("tbody tr")
            .count()
            == 6
        )
        page.locator("#history details > summary").click()
        cards = page.locator("#policy-scorecard tbody tr")
        reports = [
            Path(href).stem
            for href in cards.get_by_role("link").evaluate_all("links => links.map(a => a.href)")
        ]
        assert set(reports) == {
            "results-2026-11-30-full-policy-panel",
            "results-2026-12-01-fresh-policy-panel",
            "results-2026-12-01-reserve-policy-panel",
            "results-2026-12-01-final-policy-panel",
            "results-2026-12-01-policy-transfer-primary",
            "results-2026-12-01-policy-transfer-reserve",
            "results-2026-12-01-december-transfer",
            "results-december-list-holdout",
            "results-permission-first-holdout",
            "results-policy-release",
        }
        for row in cards.all():
            report = Path(row.get_by_role("link").get_attribute("href") or "").name
            summary = json.loads((ROOT / "validation" / report).read_text())["summary"]
            scores = summary["holdout"] if "holdout" in summary else next(iter(summary.values()))
            assert row.locator("td").all_text_contents() == [
                f"{scores[key]['span_supported_matches']} / {scores[key]['scored']}"
                for key in ("scraping", "ai")
            ]
        assert "docs/publisher-validation.md" in (
            page.get_by_role("link", name="Six decisions & source records").get_attribute("href")
            or ""
        )
        page.locator("#providers summary").click()
        assert "1 of 2" in page.locator("#provider-total").inner_text()
        assert page.locator("#comparison-table tbody tr").count() == 5
        view("compare")
        view("rules")
        assert page.get_by_text("Look at LinkedIn.", exact=True).is_visible()

        matrix = page.locator("#rules-matrix")
        assert matrix.locator("tbody tr").count() == 7
        assert matrix.get_by_role("columnheader", name="AI training").count() == 1
        bots = page.locator("#bots-select")
        assert bots.locator('optgroup[label="Individual named tokens"] option').count() == 67
        bots.select_option("Anthropic")
        assert "Claude-SearchBot" in matrix.locator("caption").inner_text()
        bots.select_option("@oai-searchbot")
        assert matrix.locator('tr[data-case="linkedin-rules"] td').all_text_contents() == [
            "Disallowed",
            "Allowed",
        ]
        assert matrix.locator('tr[data-case="akamai-site"] td').all_text_contents() == [
            "Unknown",
            "Unknown",
        ]
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")

        view("first-release")
        view("evidence")
        page.locator("#field-status").select_option("Ready")
        for section in sections.all():
            i = names.index(section.locator("h3").inner_text())
            assert section.locator(".guide-score").text_content() == totals[i]
        page.locator("#field-access").select_option("ai-training")
        assert set(visible.evaluate_all("rows => rows.map(r => r.dataset.key)")) == expected
        search = page.locator("#field-search")
        search.fill("unfindable-field-tag")
        assert visible.count() == 0
        assert jumps.count() == sections.count() == 0
        page.get_by_role("button", name="Clear filters").click()
        assert visible.count() == len(guide)
        page.locator("#field-status").select_option("Alias")
        assert visible.count() == 2
        assert jumps.count() == sections.count() == 2
        page.get_by_role("button", name="Clear filters").click()
        page.locator("#field-importance").select_option("Core")
        assert 0 < visible.count() < len(guide)
        assert set(
            visible.locator(".weight").evaluate_all(
                "cells => cells.map(c => c.firstChild.textContent)"
            )
        ) == {"Core"}
        search.fill("human.paywall_detected")
        item = visible.get_by_role("button")
        assert item.count() == 1
        panel = page.locator("#" + str(item.get_attribute("aria-controls")))
        assert panel.is_hidden()
        item.focus()
        page.keyboard.press("Enter")
        assert item.get_attribute("aria-expanded") == "true"
        assert panel.locator("h4", has_text="Case evidence").is_visible()
        assert panel.get_by_role("link", name="Validation record for letterharbor paid").count()
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        page.keyboard.press("Space")
        assert item.get_attribute("aria-expanded") == "false" and panel.is_hidden()
        assert not errors
        assert not requests
        browser.close()
