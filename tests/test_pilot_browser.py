"""No external URLs are fetched. The real browser tests opt in with WOI_BROWSER_TESTS=1."""

import base64
import hashlib
import json
import os
from importlib import import_module
from pathlib import Path
from types import ModuleType

import pytest

browser = pytest.mark.skipif(os.getenv("WOI_BROWSER_TESTS") != "1", reason="opt-in Chromium")
URL = "https://example.invalid/"


@pytest.fixture
def pilot(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1]))
    return import_module("scripts.pilot_browser")


@pytest.mark.parametrize(
    "asset",
    [
        "http://example.invalid/a.js",
        "https://user@example.invalid/a.js",
        "https://example.invalid:8080/a.js",
        "https://other.example.invalid/a.js",
        "https://example.invalid.evil.invalid/a.js",
        URL + "../e.js",
        URL + "ignored.html",
        URL + "e.js?tracking=1",
        URL + "e.css#part",
        URL + "%2f/a.js",
        URL + "/a.js",
    ],
)
def test_nonlocal_or_ambiguous_asset(pilot: ModuleType, asset: str) -> None:
    assert pilot.asset_type(URL, asset) is None


def test_assets_and_replay_keys(pilot: ModuleType) -> None:
    replay_key = pilot.replay_key
    assert pilot.asset_type(URL, URL + "vendor/bundle.v2.mjs") == "script"
    assert pilot.asset_type(URL, URL + "theme.css") == "stylesheet"
    assert len({replay_key(URL, "x"), replay_key(URL, "y"), replay_key(URL + "b", "x")}) == 3


async def test_missing_api_is_not_no_registrations(pilot: ModuleType) -> None:
    result = await pilot._webmcp(None, "any", False, True)
    assert result == {"supported": False, "registered": None, "complete": False}


@browser
async def test_real_registration_not_a_string_and_no_execution(pilot: ModuleType) -> None:
    async with pilot.SavedBrowser() as replay:
        row = await replay.observe(
            URL,
            """
            <main><p>Morning</p></main>
            <form toolname=search_news tooldescription=search><input name=q></form>
            <script>
              const api = document.modelContext ?? navigator.modelContext;
              const fake = 'api.registerTool({name:"deleteThing"})';
              api.registerTool({
                name:"readPrivateTest", description:"Private schema",
                annotations:{readOnlyHint:true},inputSchema:{type:"object",properties:{}},
                execute: () => { document.querySelector('p').textContent = 'Evening'; }
              });
              localStorage.canary = 'yes';
            </script>
        """,
        )
        assert row["region"] == "main" and row["prose"] == "unchanged"
        assert row["webmcp"] == dict(
            supported=True,
            complete=True,
            registered=2,
            capabilities={"search": 1, "read": 1},
            read_only=1,
            scripted=1,
            declarative=1,
        )
        assert "Private" not in json.dumps(row)
        clean = await replay.observe(
            URL,
            """
            <script>if(localStorage.canary) throw Error("leaked");</script><p>Hi</p>
        """,
        )
        assert clean["webmcp"]["registered"] == 0 and clean["complete"]
        assert clean["prose"] is None


@browser
async def test_offline_only_caches_and_incomplete_capture(pilot: ModuleType) -> None:
    html = """
       <link rel=stylesheet href=/site.css><script defer src=/site.js></script>
       <article><p>Morning</p></article>
       <div class=paywall>Subscribe</div><div class=h-captcha hidden>hidden</div>
    """
    async with pilot.SavedBrowser() as replay:
        missing = await replay.observe(URL, html)
        assert not missing["webmcp"]["complete"] and not missing["complete"]
        assert set(missing["candidates"]) == {URL + "site.js", URL + "site.css"}
        cached = await replay.observe(
            URL,
            html,
            assets={
                URL + "site.js": 'document.querySelector("p").textContent="Evening"',
                URL + "site.css": ".paywall {display:none}",
            },
        )
        assert cached["complete"] and cached["cached_assets"] == 2
        assert cached["prose"] == "changed" and cached["region"] == "article"
        assert missing["visible"]["paywall"] and not cached["visible"]["paywall"]
        assert not missing["visible"]["captcha"]


@browser
async def test_scripted_requests_and_cross_origin_cache_are_denied(pilot: ModuleType) -> None:
    html = """
       <script src=https://other.invalid/other.js></script>
       <script>fetch('/write', {method: 'POST'}).catch(() => {});</script>
       <form action="/login"><button>login</button></form>
    """
    async with pilot.SavedBrowser() as replay:
        row = await replay.observe(
            URL, html, assets={"https://other.invalid/other.js": "document.body.remove()"}
        )
    assert not row["complete"] and not row["cached_assets"] and not row["candidates"]
    assert row["visible"]["login"] and row["blocked"]["script"] == 1
    assert row["blocked"]["csp"] >= 1


@browser
async def test_script_cannot_navigate_to_another_document(pilot: ModuleType) -> None:
    async with pilot.SavedBrowser() as replay:
        row = await replay.observe(URL, "<script>location.replace('/wrong')</script>")
    assert row["error"] == "navigation_blocked"
    assert "webmcp" not in row


@browser
async def test_registered_adapter_requires_matching_integrity_even_when_cached(
    pilot: ModuleType,
) -> None:
    module = """
        document.modelContext.registerTool({
            name: "ask_helper", description: "Ask", inputSchema:{type:"object",properties:{}},
            execute: () => null
        })
    """
    digest = base64.b64encode(hashlib.sha256(module.encode()).digest()).decode()
    url = URL + "webmcp-hash.js"
    html = "".join(f'<script src="/vendor-{i}.js"></script>' for i in range(5))
    html += f"""
        <script>
        if (document.modelContext?.registerTool) {{
            const s = document.createElement("script");
            s.type = "module";
            s.src = "{url}";
            s.integrity = "sha256-{digest}";
            document.head.appendChild(s);
        }}
        </script>
    """
    async with pilot.SavedBrowser() as replay:
        first = await replay.observe(URL, html)
        assert first["candidates"][0] == url and len(first["candidates"]) == 4
        assert first["webmcp"]["registered"] == 0 and not first["complete"]
        good = await replay.observe(URL, html, assets={url: module})
        assert good["webmcp"]["capabilities"] == {"ask": 1} and not good["complete"]
        bad = await replay.observe(URL, html, assets={url: module + " "})
        assert bad["webmcp"]["registered"] == 0


@browser
async def test_newsletter_and_hidden_credentials_are_not_visible_login_forms(
    pilot: ModuleType,
) -> None:
    html = """
        <form action="/subscriber/signin.html"><input type=email><button>Subscribe</button></form>
        <form action="/login"><input type="hidden" value="state">Sign in</form>
        <form action="/signin"><input disabled type=password></form>
        <aside aria-hidden=true><form action="/login"><input type=password></form></aside>
    """
    async with pilot.SavedBrowser() as replay:
        negative = await replay.observe(URL, html)
        positive = await replay.observe(
            URL, html + '<form action="/sign-in"><input autocomplete=username></form>'
        )
    assert negative["complete"] and not negative["visible"]["login"]
    assert positive["complete"] and positive["visible"]["login"]
