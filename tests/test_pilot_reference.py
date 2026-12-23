"""Offline Chrome comparison: equal text length and two broken copies are not validation."""

import base64
import hashlib
import json
import os
from dataclasses import replace
from importlib import import_module
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock

import httpx
import pytest

from web_openness.client import SiteClient
from web_openness.config import ScanConfig

HOME = "https://example.org/"
browser = pytest.mark.skipif(os.getenv("WOI_BROWSER_TESTS") != "1", reason="opt-in Chromium")


@pytest.fixture
def reference(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1]))
    return import_module("scripts.pilot_reference")


def test_reference_summary_is_tied_to_a_known_sample(
    reference: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "reference.json"
    monkeypatch.setattr(reference, "OUT", path)
    monkeypatch.setattr(reference, "BUDGET", tmp_path / "reference-adapters.json")
    assert reference.load() is None
    data: dict[str, Any] = dict(
        version=1,
        cohort_sha256=reference.COHORT,
        chromium="151",
        channel="chrome",
        landing=dict(attempted=20, matched=18, unmatched=2, tools_unsupported=18, gate_equal=18),
        work=dict(attempted=105, matched=105, tools_comparable=105, gate_equal=105),
    )
    path.write_text(json.dumps(data))
    assert reference.load() == data
    budget = dict(attempted=17, matched=17, both_supported=17, reserved=17, reserved_slots=102)
    outcome = dict(version=1, cohort_sha256=reference.COHORT, chromium="151", counts=budget)
    reference.BUDGET.write_text(json.dumps(outcome))
    assert reference.load() == {**data, "adapter_budget": budget}
    budget["reserved_slots"] = 103
    with pytest.raises(ValueError, match="adapter"):
        reference.validate_budget(outcome)
    with pytest.raises(ValueError, match="cohort"):
        reference.validate({**data, "cohort_sha256": "stale"})
    for change in (
        dict(matched=19),
        dict(text_equal=1, text_comparable=0),
        dict(complete=5, missing_files=14),
        dict(gate_equal=17, gates_seen=0),
        dict(active_missing=1, missing_files=0),
        dict(prose_all=17, prose_none=2),
        dict(prose_all=1, on_screen=1, hit=2),
        dict(adapter_matched=1, adapter_cached=2),
        dict(tools_equal=1),
        dict(gate_equal=-1),
    ):
        with pytest.raises(ValueError, match="totals"):
            reference.validate({**data, "landing": {**data["landing"], **change}})


def test_article_text_needs_whole_paragraphs_in_order(reference: ModuleType) -> None:
    page = SimpleNamespace(
        requested_url=HOME, text="<article><p>First line.</p><p>Last.</p><p>Last.</p></article>"
    )
    assert reference._prose_match(page, "Menu\nFirst  line. Last. Last. Footer")["prose"] == "all"
    assert reference._prose_match(page, "First line. Last.")["prose"] == "some"
    assert reference._prose_match(page, "Last. Last. First line.")["prose"] == "some"
    assert reference._prose_match(page, "Menu NotFirst line. Last.ly")["prose"] == "none"
    page.text = "<article><p hidden>First line.</p></article>"
    assert not reference._prose_match(page, "First line.")


@browser
async def test_text_behind_overlay_is_not_a_first_screen_hit(reference: ModuleType) -> None:
    def reply(req: httpx.Request) -> httpx.Response:
        style = {
            "/": "",
            "/covered": "aside{position:fixed;inset:0;background:white}",
            "/below": "article{margin-top:1500px}",
        }[req.url.path]
        html = f"<style>{style}</style><article><p>Report.</p></article><aside>Subscribe</aside>"
        return httpx.Response(200, headers={"content-type": "text/html"}, text=html)

    async with (
        SiteClient(ScanConfig(request_delay_seconds=0), transport=httpx.MockTransport(reply)) as c,
        reference.paired.chrome.SavedBrowser() as stock,
    ):
        for path, expected in [
            ("", (True, True)),
            ("covered", (True, False)),
            ("below", (False, False)),
        ]:
            result = await reference._reference(stock.browser, await c.get(HOME + path), {}, 25)
            assert result["prose"] == "all"
            assert (result["on_screen"], result["hit"]) == expected


@browser
async def test_same_text_length_can_hide_different_prose_gate_and_tools(
    reference: ModuleType,
) -> None:
    # Use bundled Chromium on both sides so CI can exercise the native WebMCP API.
    # Only the study observer restricts which stored scripts may be executed.
    script = """
      document.querySelector('p').textContent='Access';
      document.querySelector('aside').id='paywall';
      (document.modelContext ?? navigator.modelContext).registerTool({
        name:'readStory', description:'Read article', inputSchema:{type:'object',properties:{}},
        execute() { throw Error('must not execute'); }
      });
    """

    async def run(path: str, *, missing: bool = False) -> dict[str, int]:
        html = (
            "<main><article><p>Locked</p></article></main><aside>Subscribe</aside>"
            f'<script src="{path}"></script>'
        )
        files = {HOME: ("text/html", html), HOME + path: ("text/javascript", script)}

        def reply(request: httpx.Request) -> httpx.Response:
            mime, body = files[str(request.url)]
            return httpx.Response(200, headers={"content-type": mime}, text=body)

        async with SiteClient(
            ScanConfig(request_delay_seconds=0), transport=httpx.MockTransport(reply)
        ) as client:
            page = await client.get(HOME)
            asset = await client.get(HOME + path)
        with pytest.raises(ValueError, match="unverified reference asset"):
            await reference.compare(
                stock.browser, observer, page, {HOME + path: replace(asset, body=b"changed")}
            )
        assets = {} if missing else {HOME + path: asset}
        result = await reference.compare(stock.browser, observer, page, assets)
        assert result["matched"] == 1
        assert all(isinstance(v, int) for v in result.values())
        assert "example.org" not in json.dumps(result)
        return dict(result)

    async with (
        reference.paired.chrome.SavedBrowser() as stock,
        reference.paired.PairedBrowser(compare_text=True, settle_ms=50) as observer,
    ):
        same = await run("story.js")
        assert same["prose_none"] == 1
        assert same["complete"] == same["text_equal"] == same["gate_equal"] == 1
        assert same["tools_equal"] == same["guarded_with_tools"] == same["gates_seen"] == 1
        diff = await run("story.js?opaque=unknown")
        assert diff["gates_seen"] == diff["text_comparable"] == diff["tools_comparable"] == 1
        assert diff["text_equal"] == diff["gate_equal"] == diff["tools_equal"] == 0
        assert diff["complete"] == 0
        missing = await run("story.js", missing=True)
        assert missing["prose_all"] == 1
        assert missing["text_equal"] == missing["gate_equal"] == missing["active_missing"] == 1
        assert missing["complete"] == missing["gates_seen"] == 0


@browser
async def test_blank_copies_are_not_evidence_of_readable_text(reference: ModuleType) -> None:
    transport = httpx.MockTransport(
        lambda request: httpx.Response(200, headers={"content-type": "text/html"}, text="<main/>")
    )
    async with (
        SiteClient(ScanConfig(request_delay_seconds=0), transport=transport) as client,
        reference.paired.PairedBrowser(compare_text=True, settle_ms=30) as observer,
    ):
        result = await reference.compare(observer.browser, observer, await client.get(HOME), {})
        assert result["matched"] == 1 and not result["text_comparable"] and not result["text_equal"]


async def test_cache_filter_cannot_authorize_a_request_or_spend_a_slot(
    reference: ModuleType,
) -> None:
    fetch = AsyncMock()
    cached, missing = HOME + "cached.js", HOME + "missing.js"
    bridge = reference.paired._Bridge(None, fetch, 1, cached_urls={cached})
    bridge.allowed = {missing: ("script", None)}
    assert await bridge.load(missing, "script") is None
    assert await bridge.load(cached, "script") is None
    assert bridge.row["asset_requests"] == 0
    assert bridge.reasons == {"undeclared_asset", "asset_not_cached"}
    fetch.assert_not_awaited()


@pytest.mark.parametrize(("pins", "spent"), [(0, 6), (1, 5), (2, 6)])
async def test_only_one_unique_pin_reserves_a_slot_and_never_prefetches(
    reference: ModuleType, pins: int, spent: int
) -> None:
    pin = base64.b64encode(hashlib.sha256(b"original").digest()).decode()
    declarations = "".join(f'load("{HOME}webmcp-{n}.js", "sha256-{pin}");' for n in range(pins))
    html = f"<script>if(false && document.modelContext.registerTool){{{declarations}}}</script>"
    html += "".join(f'<script src="{n}.js"></script>' for n in range(6))
    transport = httpx.MockTransport(
        lambda req: httpx.Response(200, headers={"content-type": "text/html"}, text=html)
    )
    async with SiteClient(ScanConfig(request_delay_seconds=0), transport=transport) as client:
        page = await client.get(HOME)
    urls: list[str] = []
    adapter = HOME + "webmcp-0.js"
    files = await reference.cached_responses(page, {adapter: "changed"})

    async def fetch(url: str) -> object:
        urls.append(url)
        return page if url == HOME else files.get(url)

    bridge = reference.paired._Bridge(page, fetch, 6, reserve_adapter=True)
    assert await bridge.load(HOME, "document")
    for n in range(6):
        assert await bridge.load(HOME + f"{n}.js", "script") is None
    assert urls == [HOME, *(HOME + f"{n}.js" for n in range(spent))]
    if pins == 1:
        assert "adapter_reserved" in bridge.reasons
        assert await bridge.load(adapter, "script") is None
        assert "asset_unusable" in bridge.reasons and not bridge.row["served_assets"]
        assert await bridge.load(adapter, "script") is None
        assert urls.count(adapter) == 1
    assert bridge.row["asset_requests"] == 6


def test_conflicting_adapter_pins_cannot_revert_to_an_unpinned_script(
    reference: ModuleType,
) -> None:
    adapter, ordinary = HOME + "webmcp-main.js", HOME + "ordinary.js"
    pins = [base64.b64encode(hashlib.sha256(x).digest()).decode() for x in (b"a", b"b")]
    # The first and third declarations agree. The conflict in the middle must survive.
    html = f"""
      <script src="{adapter}"></script><script src="{ordinary}"></script>
      <script>
        if(document.modelContext.registerTool) {{
          load("{adapter}", "sha256-{pins[0]}");
          load("{adapter.removeprefix("https:")}", "sha256-{pins[1]}");
          load("{adapter}", "sha256-{pins[0]}");
        }}
      </script>
    """
    page = SimpleNamespace(requested_url=HOME, text=html, robots_tags=())
    assert reference.paired.declared_assets(page) == {ordinary: ("script", None)}
    assert reference.pilot_assets.adapter(page, [adapter, ordinary]) is None
    assert reference.pilot_assets.candidates(page, [adapter, ordinary]) == [ordinary]


@browser
async def test_late_pinned_module_is_not_lost_to_unavailable_javascript(
    reference: ModuleType,
) -> None:
    adapter = HOME + "webmcp-fixture.js"
    script = """
      (document.modelContext ?? navigator.modelContext).registerTool({
        name:'searchStory', description:'Search', inputSchema:{type:'object',properties:{}},
        execute() { throw Error('must not execute'); }
      });
    """
    pin = base64.b64encode(hashlib.sha256(script.encode()).digest()).decode()
    html = "".join(f'<script src="missing-{i}.js"></script>' for i in range(12))
    html += f"""
      <main><p>Today</p></main>
      <script>
        function install(url, pin) {{
          const module = document.createElement('script');
          module.src = url; module.integrity = pin; document.head.append(module);
        }}
        addEventListener('load', () => {{
          if ((document.modelContext ?? navigator.modelContext)?.registerTool)
            install("{adapter}", "sha256-{pin}");
        }});
      </script>
    """
    transport = httpx.MockTransport(
        lambda req: httpx.Response(200, headers={"content-type": "text/html"}, text=html)
    )
    async with (
        SiteClient(ScanConfig(request_delay_seconds=0), transport=transport) as client,
        reference.paired.PairedBrowser(compare_text=True, settle_ms=100) as observer,
    ):
        page = await client.get(HOME)
        assets = await reference.cached_responses(page, {adapter: script})
        counts = await reference.compare(observer.browser, observer, page, assets)
        assert counts["adapter_matched"] == counts["adapter_budget"] == 1
        assert counts["adapter_original"] == counts["adapter_withheld"] == 0
        assert counts["adapter_cached"] == 1 and not counts["adapter_complete"]
        assert counts["active_missing"] and not counts["complete"]
        budget = await reference.compare_budget(observer, page, assets)
        assert budget["original_slots"] == budget["reserved_slots"] == 6
        assert not budget["original"] and budget["reserved"] == budget["newly_registered"] == 1
        assert not budget["reserved_complete"]

        independent = import_module("scripts.pilot_tool_replay")
        check = await independent.compare(observer.browser, page, assets)
        assert check["registered"] == 1 and check["withheld"] == 0
        assert check["served_assets"] == 1 and check["capabilities"] == {"search": 1}
        assert "searchStory" not in json.dumps(check) and "description" not in json.dumps(check)
        altered = await reference.cached_responses(page, {adapter: script + " "})
        with pytest.raises(ValueError, match="unverified tool adapter"):
            await independent.compare(observer.browser, page, altered)


@browser
async def test_large_parser_is_offline_only_and_needs_stable_matching_regions(
    reference: ModuleType,
) -> None:
    from web_openness.article_text import article_fingerprint

    cues = import_module("scripts.pilot_corroboration")
    clear = "<article><p>Visible story</p></article>"
    html = clear + "<!--" + "x" * 500_000 + "-->"
    assert article_fingerprint(clear) and article_fingerprint(html) is None
    assert cues._fingerprint(html, "article", max_chars=cues.REPLAY_CHARS) == article_fingerprint(
        clear
    )
    assert not cues._fingerprint(html * 4, "article", max_chars=cues.REPLAY_CHARS)
    transport = httpx.MockTransport(
        lambda req: httpx.Response(200, headers={"content-type": "text/html"}, text=html)
    )
    async with (
        SiteClient(ScanConfig(request_delay_seconds=0), transport=transport) as client,
        reference.paired.chrome.SavedBrowser() as browser,
    ):
        page = await client.get(HOME)
        check = await reference._reference(browser.browser, page, {}, 10, inspect=cues._expanded)
        assert check["prose"] == "unchanged" and check["region"] == "article"
        assert "Visible story" not in json.dumps(check)


@browser
async def test_independent_check_distinguishes_visible_lines_and_credential_controls(
    reference: ModuleType,
) -> None:
    check = import_module("scripts.pilot_corroboration")
    cases = {
        "/changed": """
            <article><p>Before</p></article><form action=/login><input type=password></form>
            <script>document.querySelector('p').textContent='After!'</script>""",
        "/hidden": """
            <main><p style="opacity:0">Secret</p><p>Public</p></main>
            <form aria-hidden=true action=/login><input type=password></form>""",
        "/newsletter": """
            <main><p>One<br>two</p></main>
            <form action=/subscriber/signin.html><input type=email></form>
            <form action=/login><input type=hidden></form><script src=/missing.js></script>""",
        "/two": "<article><p>One</p></article><article><p>Two</p></article>",
        "/moving": """<main><p>0</p></main>
            <script>setInterval(()=>document.querySelector('p').textContent++,20)</script>""",
    }
    transport = httpx.MockTransport(
        lambda req: httpx.Response(
            200, headers={"content-type": "text/html"}, text=cases[req.url.path]
        )
    )
    results = {}
    async with (
        SiteClient(ScanConfig(request_delay_seconds=0), transport=transport) as client,
        reference.paired.chrome.SavedBrowser() as engine,
    ):
        for path in cases:
            page = await client.get(HOME.rstrip("/") + path)
            results[path] = await reference._reference(
                engine.browser, page, {}, 30, inspect=check.inspect
            )
    changed = results["/changed"]
    assert changed["prose"] == "changed" and changed["paragraphs_laid_out"]
    assert changed["visible"]["login"] and not changed["active_missing"]
    assert not results["/hidden"]["paragraphs_laid_out"]
    assert not results["/hidden"]["visible"]["login"]
    assert results["/newsletter"]["active_missing"]
    assert results["/newsletter"]["prose"] == "unchanged"
    assert not results["/newsletter"]["visible"]["login"]
    assert "region" not in results["/two"]
    assert results["/moving"] is None
    assert all(term not in json.dumps(results) for term in ("Before", "Secret", "Public", "After!"))


@browser
async def test_runaway_resource_events_cannot_yield_a_reference(
    reference: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    def reply(req: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            headers={"content-type": "text/html"},
            text="<p>Visible</p><img src=/a><img src=/b>",
        )

    from playwright.async_api import Error

    monkeypatch.setattr(reference.paired, "MAX_ROUTES", 2)
    async with (
        SiteClient(ScanConfig(request_delay_seconds=0), transport=httpx.MockTransport(reply)) as c,
        reference.paired.chrome.SavedBrowser() as stock,
    ):
        page = await c.get(HOME)
        try:
            result = await reference._reference(stock.browser, page, {}, 30)
        except Error as exc:
            assert "closed" in str(exc).lower()
        else:
            assert result is None
