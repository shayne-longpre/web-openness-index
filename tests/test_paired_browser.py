"""Fresh browser requests with a simulated, audited transport. No external network."""

import asyncio
import base64
import hashlib
import json
import os
from datetime import UTC, datetime
from importlib import import_module
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock

import pytest

from web_openness.client import FetchResult
from web_openness.models import RequestRecord

URL = "https://example.invalid/"
HTML = "<main><p>Original</p></main>"
ORIGIN = "https://example.org"
LIBRARY = "https://cdnjs.cloudflare.com/ajax/libs/jquery/3.7.1/jquery.min.js"
STYLE = "https://cdn.jsdelivr.net/npm/bootstrap@5.0.2/dist/css/bootstrap.min.css"
browser = pytest.mark.skipif(os.getenv("WOI_BROWSER_TESTS") != "1", reason="opt-in Chromium")


@pytest.fixture
def paired(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1]))
    return import_module("scripts.paired_browser")


def response(
    url: str = URL,
    html: str = HTML,
    mime: str = "text/html",
    status: int = 200,
    headers: dict[str, str] | None = None,
) -> FetchResult:
    body = html.encode()
    evidence = RequestRecord(
        requested_url=url,
        started_at=datetime.now(UTC),
        elapsed_ms=1,
        response_bytes=len(body),
        content_sha256=hashlib.sha256(body).hexdigest(),
    )
    return FetchResult(
        url,
        url,
        status,
        None,
        {"content-type": mime, **(headers or {})},
        body,
        False,
        None,
        evidence,
    )


def test_exact_declared_assets_only(paired: ModuleType) -> None:
    page = response(
        html="""
      <script src=/app.js?v=13></script><script src=/s.js?key=secret></script>
      <script src=https://cdn.invalid/main.js></script><script src=http://example.invalid/a.js></script>
      <script src=/form/action></script><script src=/style.css></script>
      <link rel=stylesheet href=/theme.css><link rel=preload href=/other.css>
      <link rel=modulepreload href=/module.mjs><link rel=preload as=script href=/chunk.js>
      <link rel=preload as=style href=/dark.css><link rel=preload as=image href=/no.js>
      <link rel=modulepreload href=//cdn.invalid/cross.js>
      <script src="https://[invalid/test.js"></script>
    """
    )
    assert paired.declared_assets(page) == {
        URL + "app.js?v=13": ("script", None),
        URL + "theme.css": ("stylesheet", None),
        URL + "dark.css": ("stylesheet", None),
        URL + "module.mjs": ("script", None),
        URL + "chunk.js": ("script", None),
    }


def test_manifest_rejects_ambiguous_or_unreviewed_files(paired: ModuleType, tmp_path: Path) -> None:
    path = tmp_path / "manifest.json"
    pin = "c" * 64
    manifest = paired.external.ExternalAssets
    for bad in (
        LIBRARY + "?v=123",
        LIBRARY + "#",
        LIBRARY + "?session=abc",
        LIBRARY.replace("jquery.min.js", "../app.js"),
        LIBRARY.replace("jquery.min.js", "%2E/app.js"),
        LIBRARY.replace("jquery.min.js", "asset.html"),
        LIBRARY.replace("https://", "https://user@"),
        LIBRARY.replace(".com/", ".com:443/"),
        LIBRARY.replace("3.7.1", "latest"),
        LIBRARY.replace("jquery/", "analytics/"),
        LIBRARY.replace(".com/", ".com.evil.net/"),
        "https://example.org/asset.js",
    ):
        with pytest.raises(ValueError):
            manifest({ORIGIN: {bad: pin}})
    bad_maps: tuple[dict[str, dict[str, str]], ...] = (
        {},
        {ORIGIN: {}},
        {ORIGIN + "/": {LIBRARY: pin}},
        {ORIGIN: {LIBRARY: "sha256-abc"}},
        {ORIGIN: {LIBRARY: pin, STYLE: pin}},
        {ORIGIN: {LIBRARY.replace(".js", f"{i}.js"): pin for i in range(6)}},
    )
    for bad_map in bad_maps:
        with pytest.raises(ValueError):
            manifest(bad_map)
    with pytest.raises(ValueError) as message:
        manifest({"https://name:private@example.org": {LIBRARY: pin}})
    assert "private" not in str(message.value)
    path.write_text(f'{{"{ORIGIN}":{{"{LIBRARY}":"{pin}","{LIBRARY}":"{pin}"}}}}')
    with pytest.raises(ValueError, match="duplicate"):
        paired.external.load(path)
    path.write_text(json.dumps({ORIGIN: {LIBRARY: pin}}))
    reviewed = paired.external.load(path)
    with pytest.raises(TypeError):
        reviewed.for_page(ORIGIN)[LIBRARY] = "e" * 64
    with pytest.raises(ValueError):
        paired.PairedBrowser(asset_policy="reviewed")
    with pytest.raises(ValueError):
        paired.PairedBrowser(asset_policy="site", external_assets=reviewed)


def test_reviewed_plan_requires_anonymous_markup_and_matching_origin(paired: ModuleType) -> None:
    pin = "c" * 64
    manifest = paired.external.ExternalAssets({ORIGIN: {LIBRARY: pin}})

    def plan(html: str, origin: str = ORIGIN, policy: str = "reviewed") -> Any:
        return paired._asset_plan(
            response(origin + "/", html),
            expanded_assets=True,
            policy=policy,
            external_assets=manifest,
        )

    script = f'<script src="{LIBRARY}"></script>'
    assert plan(script) == ({LIBRARY: ("script", pin)}, (LIBRARY,))
    assert plan(script, "https://www.example.org") == ({}, ())
    assert plan(script, policy="site") == ({}, ())
    for html in (
        f'<link rel="preload" as="script" href="{LIBRARY}">',
        f'<link rel="stylesheet" href="{LIBRARY}">',
        f'<script src="{LIBRARY}" crossorigin="use-credentials"></script>',
        f'<script type="text/template" src="{LIBRARY}"></script>',
        f'<script>document.createElement("script").src="{LIBRARY}"</script>',
        f'{script}<script src="{LIBRARY}" crossorigin="use-credentials"></script>',
        *(
            f"<{tag}>{script}</{tag}>"
            for tag in ("noscript", "textarea", "title", "template", "iframe")
        ),
    ):
        assert plan(html) == ({}, ())


@pytest.mark.parametrize("digest", ["sha256", "sha384", "sha512"])
async def test_pinned_external_sheet_cannot_extend_scope(paired: ModuleType, digest: str) -> None:
    sheet = '@import "next.css";body {color:initial}'
    pin = digest + "-" + base64.b64encode(hashlib.new(digest, sheet.encode()).digest()).decode()
    page = response(ORIGIN + "/", f'<link rel="stylesheet" href="{STYLE}">')
    fetch = AsyncMock(side_effect=[page, response(STYLE, sheet, "text/css")])
    bridge = paired._Bridge(
        page,
        fetch,
        6,
        expanded_assets=True,
        asset_policy="reviewed",
        external_assets=paired.external.ExternalAssets({ORIGIN: {STYLE: pin}}),
    )
    assert await bridge.load(page.requested_url, "document")
    assert await bridge.load(STYLE, "stylesheet")
    assert not bridge.allowed and fetch.await_count == 2


@pytest.mark.parametrize(
    ("html", "entry"),
    [
        ('<script type="module" src="main.mjs"></script>', "main.mjs"),
        (
            '<script type="module" src="main.mjs"></script>'
            '<script fetchpriority="high" src="reader.js"></script>',
            "reader.js",
        ),
        (
            '<script type="module" src="a.js"></script><script type="module" src="b.js"></script>',
            None,
        ),
        ('<script fetchpriority="low" type="module" src="unused.mjs"></script>', None),
        ('<script nomodule fetchpriority="high" src="fallback.js"></script>', None),
        ('<script type="module" src="//another.invalid/app.js"></script>', None),
        ('<script type="module" src="app.js?session=private"></script>', None),
        ('<script type="module" src="https://[invalid/path.js"></script>', None),
        ('<link rel="modulepreload" href="dependency.mjs">', None),
    ],
)
def test_priority_never_authorizes_a_new_url(
    paired: ModuleType, html: str, entry: str | None
) -> None:
    page = response(html=html)
    allowed, held = paired._asset_plan(page, expanded_assets=True, policy="critical")
    assert allowed == paired.declared_assets(page, expanded_assets=True)
    assert held == ((URL + entry,) if entry else ())


@browser
async def test_prioritized_entry_changes_gate_without_extra_requests(paired: ModuleType) -> None:
    # A late module installs a barrier. No filename or host is a detection rule.
    html = HTML + "".join(f'<script src="chunk-{i}.js"></script>' for i in range(7))
    html += '<script type="module" src="847.js"></script>'
    page = response(html=html)
    visits = []

    async def fetch(url: str) -> FetchResult:
        if url == URL:
            return page
        visits.append(url)
        script = (
            "document.querySelector('main').id='paywall'" if url == URL + "847.js" else "void 0"
        )
        return response(url, script, "text/javascript")

    for policy in ("fifo", "critical"):
        visits.clear()
        async with paired.PairedBrowser(asset_policy=policy, settle_ms=75) as observer:
            row = await observer.observe(page, fetch, max_assets=6)
        assert len(visits) == len(set(visits)) == row["asset_requests"] == 6
        assert row["visible"]["paywall"] == (policy == "critical")
        assert not row["complete"]


def test_only_literal_top_level_stylesheet_imports(paired: ModuleType) -> None:
    style = URL + "styles/main.css"
    css = """@import "base.css"; @import url(../print.css); @import url('/last.css');
             body{background:url('/thumbnail.png')} /* @import "/never.css"; */"""
    assert list(paired._imports(URL, style, css)) == [
        URL + "styles/base.css",
        URL + "print.css",
        URL + "last.css",
    ]
    for raw in ("//cdn.invalid/evil.css", "/secret.css?token=a", "/submit", "/test.js"):
        assert not list(paired._imports(URL, style, f'@import "{raw}";'))


def test_expanded_declarations_respect_tenant_boundary_and_static_paths(paired: ModuleType) -> None:
    origin = "https://www.site.github.io/"
    allowed = [
        "https://cdn2.site.github.io/app.js?222333",
        "https://static.site.github.io/main.mjs?rev=abcdef12",
        "https://site.github.io/nav.js?build=4.0.2",
        origin + "lib.js?1.0.2",
    ]
    denied = [
        "https://cdn.github.io/lib.js",
        "https://static.site.github.io.example.org/lib.js",
        "https://cdn.site.github.io:8080/lib.js",
        "https://user@cdn.site.github.io/lib.js",
        "https://admin.site.github.io/lib.js",
        "https://test.cdn.site.github.io/lib.js",
        "http://static.site.github.io/lib.js",
        origin + "app.js?rev=abc123&token=x",
        origin + "app.js?t=arbitrary",
        origin + "app.js?key=abcdef00",
        origin + "app.js?" + "0" * 50,
    ]
    page = response(origin, "".join(f'<script src="{u}"></script>' for u in allowed + denied))
    assert not paired.declared_assets(page)
    assert set(paired.declared_assets(page, expanded_assets=True)) == set(allowed)
    css = '@import "inner.css?202612"; @import "inner.css?token=xx";'
    assert list(paired._imports(origin, origin + "main.css", css, expanded_assets=True)) == [
        origin + "inner.css?202612"
    ]


def test_site_policy_accepts_only_static_build_paths_and_known_sibling_roles(
    paired: ModuleType,
) -> None:
    root = "https://www.team.github.io/"
    sibling = "https://static-assets.team.github.io/"
    entry = sibling + "chunks/%5Bslug%5D/app.js?dpl=dpl_" + "X" * 28
    valid = [
        root + "reader%20view+tools.js",
        root + "app/(docs)/main.js?dpl=" + "a" * 40,
        "https://assets-cdn.team.github.io/view.js?cb=21453250",
        "https://cdn-useast1.team.github.io/app.js?h=abcd1234",
    ]
    denied = [
        sibling + "app.js?dpl=dpl_secret",
        entry + "&session=unsafe",
        sibling + "a.js?token=abc12345",
        sibling + "a%2fb.js",
        sibling + "a%2eb.js",
        sibling + "a%25b.js",
        sibling + "a%3Fb.js",
        "https://static-assets.other.github.io/a.js",
        "https://static-assets.github.io/a.js",
        "https://media.team.github.io.evil.org/a.js",
        "https://admin.team.github.io/a.js",
        "https://test.assets-cdn.team.github.io/a.js",
        "http://media.team.github.io/a.js",
        "https://media.team.github.io:8443/a.js",
        "https://user@media.team.github.io/a.js",
    ]
    html = "".join(f'<script src="{u}"></script>' for u in valid + denied)
    page = response(root, html + f'<script type="module" src="{entry}"></script>')
    assert paired._asset_plan(page, expanded_assets=True, policy="critical") == ({}, ())
    allowed, priority = paired._asset_plan(page, expanded_assets=True, policy="site")
    assert set(allowed) == {*valid, entry}
    assert priority == (entry,)
    style = sibling + "main.css"
    css = (
        '@import "theme.css?h=abcd1234";'
        '@import "//cdn.team.github.io/sibling.css";'
        '@import "/secret.css?token=abc12345";'
    )
    assert list(paired._imports(root, style, css, expanded_assets=True, site_assets=True)) == [
        sibling + "theme.css?h=abcd1234"
    ]


async def test_discarded_playwright_objects_are_isolated_per_visit(paired: ModuleType) -> None:
    error = pytest.importorskip("playwright.async_api").Error("private detail")
    fetch = AsyncMock()
    bridge = paired._Bridge(response(), fetch, 3)
    route = SimpleNamespace(
        request=SimpleNamespace(method="GET", url=URL + "image.jpg", resource_type="image"),
        abort=AsyncMock(side_effect=error),
    )
    await bridge.route(route)
    assert bridge.stopped and bridge.row["error"] == "route_failure"
    driver = paired.PairedBrowser()
    driver.browser = SimpleNamespace(version="local", new_context=AsyncMock(side_effect=error))
    observation = await driver.observe(response(), fetch)
    assert observation["error"] == "Error" and not observation["complete"]
    assert "private detail" not in json.dumps(observation)
    fetch.assert_not_called()


@browser
async def test_local_resource_storm_does_not_block_next_visit(
    paired: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(paired, "MAX_ROUTES", 8)
    html = HTML + "<script>for(let i=0;i<35;i++) new Image().src='/pixel/'+i</script>"
    fixture = response(html=html)
    fetch = AsyncMock(return_value=fixture)
    async with paired.PairedBrowser(settle_ms=150, timeout=10) as browser:
        bad = await browser.observe(fixture, fetch)
        assert not bad["complete"] and bad["error"] == "browser_event_limit"
        fetch.assert_awaited_once_with(URL)
        plain = response()
        good = await browser.observe(plain, AsyncMock(return_value=plain))
        assert good["complete"] and good["visible_text_chars"]


@browser
@pytest.mark.parametrize(
    ("headers", "works"),
    [
        ({"access-control-allow-origin": "*"}, True),
        ({"access-control-allow-origin": "https://www.example.org"}, True),
        ({"access-control-allow-origin": "https://unrelated.example.org"}, False),
        ({}, False),
        ({"cross-origin-resource-policy": "same-origin"}, False),
    ],
)
async def test_expanded_static_module_obeys_site_permissions(
    paired: ModuleType, headers: dict[str, str], works: bool
) -> None:
    origin = "https://www.example.org/"
    script = "https://assets.example.org/main.mjs?202612"
    page = response(origin, HTML + f'<script type="module" src="{script}"></script>')
    seen = []

    async def fetch(url: str, *, asset_origin: str | None = None) -> FetchResult:
        seen.append(url)
        assert asset_origin == (None if url == origin else origin.rstrip("/"))
        if url == origin:
            return page
        return response(
            url, 'document.querySelector("p").textContent="New"', "text/javascript", headers=headers
        )

    async with paired.PairedBrowser(settle_ms=50) as visit:
        control = await visit.observe(page, fetch)
        assert seen == [origin] and not control["complete"]
        wider = await visit.observe(page, fetch, max_assets=12, expanded_assets=True)
    assert seen == [origin, origin, script]
    assert wider["complete"] is works
    assert wider["browser_prose"] == ("changed" if works else "unchanged")
    if not works:
        assert {"asset_policy", "asset_rejected"} & set(wider["incomplete_reasons"])


@browser
async def test_static_styles_obey_origin_policy_and_callback_denial(paired: ModuleType) -> None:
    origin = "https://www.example.org/"
    style = "https://assets.example.org/base.css?1.4"
    child = "https://assets.example.org/import.css?2.1"
    page = response(origin, f'<link rel=stylesheet href="{style}"><input type=search>')
    seen = []

    async def fetch(url: str) -> FetchResult | None:
        seen.append(url)
        if url == origin:
            return page
        if url == style:
            return response(url, '@import "import.css?2.1"; input { display:none }', "text/css")
        return None

    async with paired.PairedBrowser(expanded_assets=True, settle_ms=50) as visit:
        wider = await visit.observe(page, fetch)
        assert seen == [origin, style, child]
        assert not wider["complete"] and "asset_unavailable" in wider["incomplete_reasons"]
        assert wider["served_assets"] == 1 and not wider["agent"]["search"]
        page = response(origin, page.text, headers={"content-security-policy": "style-src 'self'"})
        seen.clear()
        blocked = await visit.observe(page, fetch)
    assert seen == [origin] and blocked["agent"]["search"]
    assert not blocked["complete"] and "csp" in blocked["incomplete_reasons"]


@browser
async def test_guarded_css_and_module_preload_affect_the_page(paired: ModuleType) -> None:
    requests = []
    html = """
      <link rel=stylesheet href="/styles/app.css">
      <link rel=modulepreload href="/chunk.mjs">
      <script type=module src="/main.mjs"></script>
      <main><p>Original</p><input type=search></main>
    """
    files = {
        URL: (html, "text/html"),
        URL + "styles/app.css": ('@import "base.css";', "text/css"),
        URL + "styles/base.css": ("input {display: none}", "text/css"),
        URL + "chunk.mjs": ("export const text = 'New';", "text/javascript"),
        URL + "main.mjs": (
            "import {text} from './chunk.mjs'; document.querySelector('p').textContent=text;",
            "application/javascript",
        ),
    }

    async def fetch(url: str) -> FetchResult:
        requests.append(url)
        return response(url, *files[url])

    async with paired.PairedBrowser(settle_ms=80) as visit:
        row = await visit.observe(response(), fetch, max_assets=4)
    assert set(requests) == set(files) and len(requests) == len(files)
    assert row["complete"] and not row["incomplete_reasons"]
    assert row["asset_requests"] == row["asset_limit"] == 4
    assert row["browser_prose"] == "changed" and not row["agent"]["search"]


@browser
async def test_browser_fetches_new_document_observes_tools_without_using_them(
    paired: ModuleType,
) -> None:
    requests = []
    html = """
      <link rel=stylesheet href=/style.css><script defer src="/main.js?v=10"></script>
      <main><p>Original</p><div id=paywall>Private</div></main>
      <form action=/search><input type=search><button>Search</button></form>
      <textarea aria-label="Ask us"></textarea>
      <input hidden type=search><input type=search readonly>
    """

    async def fetch(url: str) -> FetchResult:
        requests.append(url)
        if url == URL:
            return response(html=html)
        if url.endswith(".css"):
            return response(url, "#paywall{display:none}", "text/css")
        return response(
            url,
            """
          document.querySelector('p').textContent = 'New';
          document.modelContext.registerTool({name:'ask_store',description:'Private',
            inputSchema:{type:'object',properties:{}},
            execute:()=>{document.querySelector('p').remove()}});
        """,
            "text/javascript",
        )

    async with paired.PairedBrowser(settle_ms=50) as visit:
        row = await visit.observe(response(), fetch)
    assert requests[0] == URL and sorted(requests[1:]) == [URL + "main.js?v=10", URL + "style.css"]
    assert row["status"] == 200 and not row["same_body"] and row["complete"]
    assert row["asset_requests"] == row["served_assets"] == 2 and not row["visible"]["paywall"]
    assert row["agent"] == dict(paragraphs=1, forms=1, search=1, ask=1)
    assert row["prose"] == "changed" and row["region"] == "main"
    assert row["webmcp"]["capabilities"] == {"ask": 1}
    assert all(
        s not in json.dumps(row) for s in ("Private", "main.js", "ask_store", "Original", URL)
    )


@browser
async def test_fresh_denial_never_runs_body_or_retries(paired: ModuleType) -> None:
    requests: list[str] = []
    async with paired.PairedBrowser(settle_ms=30) as visit:
        for status in (403, 429, 302):
            requests.clear()

            async def fetch(url: str, code: int = status) -> FetchResult:
                requests.append(url)
                return response(url, "<script src=/never.js></script>", status=code)

            row = await visit.observe(response(), fetch)
            assert requests == [URL] and row["status"] == status
            assert not row["complete"] and "webmcp" not in row


@browser
async def test_site_policy_and_transport_limits(paired: ModuleType) -> None:
    requests = []
    html = """
        <script src=/a.js></script><script src=/b.js></script>
        <script src=https://other.invalid/evil.js></script>
        <script>
          document.querySelector("p").remove();
          fetch('/write',{method:'POST'}).catch(() => {});
        </script>
        <main><p>Original</p></main>
    """

    async def fetch(url: str) -> FetchResult:
        requests.append(url)
        if url == URL:
            return response(html=html, headers={"content-security-policy": "script-src 'self'"})
        return response(url, "document.title='Hi'", "text/javascript")

    async with paired.PairedBrowser(settle_ms=50) as visit:
        row = await visit.observe(response(), fetch, max_assets=1)
    assert requests == [URL, URL + "a.js"]
    assert not row["complete"] and row["blocked"]["script"] and row["blocked"]["csp"]
    assert row["served_assets"] == 1 and not row["webmcp"]["complete"]
    assert {"asset_budget", "csp"} <= set(row["incomplete_reasons"])


@browser
async def test_asset_stop_cancels_unstarted_requests(paired: ModuleType) -> None:
    requests = []

    async def fetch(url: str) -> FetchResult:
        requests.append(url)
        if url == URL:
            return response(html="<script src=/a.js></script><script src=/b.js></script>")
        await asyncio.sleep(0.01)
        return response(url, "", "text/javascript", 429)

    async with paired.PairedBrowser(settle_ms=50) as visit:
        row = await visit.observe(response(), fetch)
    assert requests == [URL, URL + "a.js"]
    assert row["asset_stop_status"] == 429 and not row["complete"]
    assert "asset_stop" in row["incomplete_reasons"]


@browser
async def test_two_fresh_bodies_cannot_be_confused_with_a_script_change(paired: ModuleType) -> None:
    async def fetch(url: str) -> FetchResult:
        return response(url, "<main><p>Server response for browser</p></main>")

    async with paired.PairedBrowser(settle_ms=50) as visit:
        row = await visit.observe(response(), fetch)
    assert row["complete"] and row["same_body"] is False
    assert row["prose"] == "changed" and row["browser_prose"] == "unchanged"


@browser
async def test_guarded_no_script_generated_requests(paired: ModuleType) -> None:
    requests = []

    async def fetch(url: str) -> FetchResult:
        requests.append(url)
        return response(
            html="""
            <script>
              const s = document.createElement('script');
              s.src='/invented.js'; document.head.appendChild(s);
              fetch('/write', {method:'POST'}).catch(() => {});
            </script>
            <script src=https://cdn.invalid/a.js></script>
            <input aria-label="Asking price"><input aria-label="Ask" disabled>
        """
        )

    async with paired.PairedBrowser(settle_ms=80) as visit:
        row = await visit.observe(response(), fetch)
    assert requests == [URL] and not row["complete"]
    assert row["blocked"]["script"] == 2 and row["blocked"]["csp"]
    assert {"cross_origin", "undeclared_asset", "csp"} <= set(row["incomplete_reasons"])
    assert not row["agent"]["ask"]


@browser
@pytest.mark.parametrize(
    "change", ["history.replaceState({}, '', '/moved')", "location.href='/moved'"]
)
async def test_changed_address_does_not_inherit_original_result(
    paired: ModuleType, change: str
) -> None:
    requests = []

    async def fetch(url: str) -> FetchResult:
        requests.append(url)
        return response(html=f"<main>Original</main><script>{change}</script>")

    async with paired.PairedBrowser(settle_ms=100) as visit:
        row = await visit.observe(response(), fetch)
    assert requests == [URL]
    assert not row["complete"] and row["error"] == "navigation_blocked"
    assert "/moved" not in json.dumps(row)


@browser
async def test_script_error_is_distinct_from_collector_omission(paired: ModuleType) -> None:
    async def fetch(url: str) -> FetchResult:
        return response(url, "<script>throw new Error('private detail')</script>")

    async with paired.PairedBrowser(settle_ms=50) as visit:
        row = await visit.observe(response(), fetch)
    assert row["incomplete_reasons"] == ["script_error"]
    assert row["script_errors"] == 1 and not row["complete"]
    assert "private detail" not in json.dumps(row)


@browser
async def test_deadline_cancels_inflight_fetch_and_queue(paired: ModuleType) -> None:
    seen = []
    cancel = asyncio.Event()

    async def fetch(url: str) -> FetchResult:
        seen.append(url)
        if url == URL:
            return response(html="<script src=/a.js></script><script src=/b.js></script>")
        try:
            await asyncio.sleep(10)
        finally:
            cancel.set()
        pytest.fail("late request escaped deadline")

    async with paired.PairedBrowser(timeout=1) as visit:
        row = await visit.observe(response(), fetch)
        assert cancel.is_set() and row["error"] == "TimeoutError"
        assert len(seen) == 2 and not row["complete"]


@browser
async def test_matched_study_view_rechecks_delayed_content(paired: ModuleType) -> None:
    page = response(
        html=HTML + "<script>setTimeout(()=>document.body.append('Changed'),500)</script>"
    )

    async def fetch(url: str) -> FetchResult:
        assert url == URL
        return page

    async with paired.PairedBrowser(compare_text=True, asset_policy="site", settle_ms=30) as visit:
        row = await visit.observe(page, fetch)
    assert row["settled"] is False
    assert "changing_page" in row["incomplete_reasons"]
    assert not row["complete"] and not row["webmcp"]["complete"]
