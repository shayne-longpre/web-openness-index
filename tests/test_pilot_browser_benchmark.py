"""No public requests: synthetic controls and an immutable, outcome-blind sample."""

import json
import os
from collections import Counter
from importlib import import_module
from pathlib import Path
from types import ModuleType, SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest

from web_openness.client import FetchResult, SiteClient
from web_openness.config import ScanConfig


@pytest.fixture
def benchmark(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1]))
    return import_module("scripts.pilot_browser_benchmark")


def test_draw_preserves_rank_bands_and_ignores_site_outcomes(benchmark: ModuleType) -> None:
    targets = [
        dict(host=f"{band}-{i}.org", stratum_upper=band)
        for band in benchmark.BANDS
        for i in range(30)
    ]
    chosen = benchmark.draw(targets)
    assert Counter(t["stratum_upper"] for t in chosen) == dict.fromkeys(benchmark.BANDS, 20)
    assert chosen == benchmark.draw(targets[::-1])
    with pytest.raises(ValueError, match="stratum"):
        benchmark.draw(targets[:-11])


async def test_never_reuse_the_wrong_visit(
    benchmark: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    receipt = dict(at="today", sha256="expected")
    visit = dict(host="example.org", source="crux-wave-1", at="today", html_sha256="expected")
    raw = dict(host=visit["host"], requests=[receipt])
    monkeypatch.setattr(benchmark.sources, "primary", lambda _: raw)
    saved = AsyncMock()
    monkeypatch.setattr(benchmark.sources, "saved_page", saved)
    for change in [dict(at="earlier"), dict(html_sha256="different"), dict(host="www.example.org")]:
        with pytest.raises(ValueError, match=r"stale|origin"):
            await benchmark.captured({}, {**visit, **change})
    assert not await benchmark.captured({}, dict(visit, source="paired"))
    saved.assert_not_awaited()
    await benchmark.captured({}, visit)
    saved.assert_awaited_once_with(receipt)


async def test_missing_and_refused_sites_stay_in_the_draw(
    benchmark: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    rows = []
    for band in benchmark.BANDS:
        for i in range(20):
            host = f"{band}-{i}.org"
            target = dict(stratum_upper=band, url=f"https://{host}/")
            visit = dict(
                sample=host, rules_outcome="parsed", page_outcome="excluded" if i else "html"
            )
            rows.append((target, visit))
    captured = AsyncMock(return_value=None)
    monkeypatch.setattr(benchmark, "captured", captured)
    monkeypatch.setattr(benchmark, "sample", lambda: rows)
    monkeypatch.setattr(benchmark, "OUT", tmp_path / "report.json")
    data = await benchmark.evaluate(rows)
    assert captured.await_count == 3
    assert all(group["outcomes"] == {"policy": 19, "html": 1} for group in data["bands"].values())
    assert not benchmark.markdown()
    benchmark.OUT.write_text(json.dumps(data))
    rows[0][1]["dns_at"] = "later"
    assert "Of 60 sites, 3 returned" in benchmark.markdown()
    rows[0][1]["at"] = "later"
    assert not benchmark.markdown()
    rows[0][1].pop("at")
    data["bands"]["1000"]["comparison"]["complete"] = 1
    benchmark.OUT.write_text(json.dumps(data))
    with pytest.raises(ValueError, match="totals"):
        benchmark.load()


@pytest.mark.skipif(os.getenv("WOI_CHROME_TESTS") != "1", reason="opt-in stock Chrome")
async def test_full_local_files_have_independently_labeled_outcomes(benchmark: ModuleType) -> None:
    ref = benchmark.ref
    home = "https://example.org/"
    # Each page has one stylesheet, one script and a known notice outcome.
    cases = [
        ("", "", None),
        ("<aside id=paywall>Subscribe</aside>", "aside{display:none}", None),
        ("<aside id=paywall>Subscribe</aside>", "", "paywall"),
        ("<form action=/signin><input type=password></form>", "", "login"),
        ("<form action=/login><button>Log in</button></form>", "", "login"),
        ("<form action=/subscriber/signin><input type=email></form>", "", None),
        ("<form action=/login><input type=hidden>Sign in</form>", "", None),
        ("<div id=onetrust-banner-sdk>Cookies</div>", "", "cookie_wall"),
        ("<section class=h-captcha>Verify</section>", "", "captcha"),
    ]
    html = (
        '<link rel="stylesheet" href="/view.css"><article><p>Before</p></article>'
        '<script src="/app.js"></script>'
    )
    transport = httpx.MockTransport(
        lambda req: httpx.Response(200, headers={"content-type": "text/html"}, text=html)
    )
    async with SiteClient(ScanConfig(request_delay_seconds=0), transport=transport) as client:
        page = await client.get(home)

    async def fetch(url: str) -> FetchResult:
        return page if url == home else assets[url]

    async with (
        ref.stock_browser() as chrome,
        ref.paired.PairedBrowser(compare_text=True, settle_ms=75) as observer,
    ):
        for notice, css, expected in cases:
            script = (
                "document.querySelector('p').innerText='After';"
                f"document.body.insertAdjacentHTML('beforeend',{json.dumps(notice)});"
            )
            assets = await ref.cached_responses(
                page, {home + "app.js": script, home + "view.css": css or "article{color:black}"}
            )
            reference = await ref._reference(chrome, page, assets, 75)
            observed = await observer.observe(page, fetch)
            assert observed["served_assets"] == reference["served_assets"] == len(assets) == 2
            assert observed["complete"] and not observed["blocked"]
            assert not reference["missing"] and not reference["errors"]
            assert reference["prose"] == "none"
            assert observed["browser_prose"] == "changed"
            assert observed["text_sha256"] == reference["text_sha256"]
            assert observed["visible"] == reference["visible"]
            assert {k for k, v in reference["visible"].items() if v} == (
                {expected} if expected else set()
            )


def test_landing_reference_excludes_unmatched_and_blank_pairs(
    benchmark: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    rows: list[tuple[dict[str, str], dict[str, str]]] = [({}, {})] * 4
    path = tmp_path / "summary.json"
    monkeypatch.setattr(benchmark, "landings", lambda: rows)
    monkeypatch.setattr(benchmark, "fingerprint", lambda _: "panel")
    monkeypatch.setattr(benchmark, "LANDINGS", path)
    counts = dict(
        attempted=3,
        unavailable=1,
        unmatched=1,
        matched=2,
        text_comparable=1,
        text_equal=1,
        gates_seen=1,
        positive_gate_equal=1,
        complete=0,
        missing_files=2,
    )
    data = dict(sites=4, snapshot="panel", counts=counts)
    path.write_text(json.dumps(data))
    assert benchmark.load_landings() == data
    for invalid in (
        dict(text_equal=2),
        dict(positive_gate_equal=2),
        dict(complete=1),
        dict(attempted=4),
        dict(unmatched=0),
    ):
        path.write_text(json.dumps(dict(data, counts=counts | invalid)))
        with pytest.raises(ValueError, match="inconsistent landing"):
            benchmark.load_landings()


def test_file_budget_counts_distinct_files_sibling_policy_and_external_hosts(
    benchmark: ModuleType,
) -> None:
    scripts = "".join(f'<script src="/s{i}.js"></script>' for i in range(5))
    page = SimpleNamespace(requested_url="https://example.org/", text=scripts + scripts)
    assert benchmark.file_budget(page)["six"] == 1
    page.text += '<link rel="stylesheet" href="https://cdn.example.org/base.css">'
    result = benchmark.file_budget(page)
    assert result["six"] == 0 and result["twelve"] == 1 and not result["external"]
    page.text += '<script src="https://example.net/app.js"></script>'
    result = benchmark.file_budget(page)
    assert result["external"] == 1 and not result["within_policy"] and not result["twelve"]
