"""Exercise the second GET and its 37-cell score without public DNS or a live site."""

import asyncio
import hashlib
import json
import os
from contextlib import nullcontext
from dataclasses import replace
from datetime import UTC, datetime
from importlib import import_module
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any

import httpx
import pytest

HOST = "www.example.org"
ROOT = f"https://{HOST}/"
RULES = ROOT + "robots.txt"
HTML = "<main><p>Original</p></main>"
POLICY = "User-agent: *\nAllow: /\nDisallow: /private/"
SAMPLE = dict(host=HOST, domain="example.org", review_status="archive_only")


@pytest.fixture
def pairs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1]))
    paired = import_module("scripts.pilot_pairs")
    monkeypatch.setattr(
        paired.visit,
        "CONFIG",
        replace(paired.CONFIG, request_delay_seconds=0, politeness_db_path=None),
    )
    monkeypatch.setattr(paired.follow, "_paused", lambda: False)
    cease = tmp_path / "cease"
    cease.touch()
    monkeypatch.setattr(paired.runner.pilot, "CEASE", cease)
    return paired


async def test_cancelled_asset_keeps_slot_and_stops_both_arms(
    pairs: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    fidelity = pairs.visit.pilot_fidelity
    asset = ROOT + "app.js"
    calls = []
    statuses: list[int | None] = []
    monkeypatch.setattr(fidelity, "declared_assets", lambda *a, **kw: {asset: ("script", None)})
    monkeypatch.setattr(fidelity, "policy_allows", lambda *a: True)
    monkeypatch.setattr(fidelity.follow, "_available", lambda *a: True)

    async def get(url: str, **kw: object) -> None:
        calls.append(url)
        raise asyncio.CancelledError

    async def observe(page: object, fetch: Any, **kw: object) -> dict[str, object]:
        with pytest.raises(asyncio.CancelledError):
            await fetch(asset)
        assert await fetch(ROOT + "style.css") is None
        return {}

    context = SimpleNamespace(domain=HOST, page_url=ROOT)
    pair, second = await fidelity.compare(
        object(),
        context,
        SimpleNamespace(observe=observe),
        SimpleNamespace(get=get),
        lambda: True,
        statuses,
        desktop=object(),
    )
    assert statuses == [None] and calls == [asset]
    assert pair["comparison_stopped"] and second is None


def receipt(url: str, text: str, status: int) -> dict[str, Any]:
    return dict(
        url=url,
        text=text,
        at=datetime.now(UTC).isoformat(),
        status=status,
        headers={"content-type": "text/plain" if url == RULES else "text/html"},
        truncated=False,
        error=None,
        sha256=hashlib.sha256(text.encode()).hexdigest() if text else None,
        robots_tags=[],
        cookie_names=[],
    )


def visit(*, rules: str = POLICY, code: int = 200, html: str = HTML) -> dict[str, Any]:
    return dict(
        host=HOST,
        source="paired",
        end="home",
        requests=[receipt(RULES, rules, code), receipt(ROOT, html, 200)],
    )


def result() -> dict[str, Any]:
    return dict(host=HOST, end="home", status=[200, 200], dispatch=[])


class LocalTransport(httpx.MockTransport):
    """The real SiteClient still enforces URL, robots and cookie handling."""

    def __init__(self, responses: list[httpx.Response]) -> None:
        self.calls: list[httpx.Request] = []
        self.dispatch: list[str] = []
        self.next_host = 0.0

        def reply(req: httpx.Request) -> httpx.Response:
            self.calls.append(req)
            self.dispatch.append(datetime.now(UTC).isoformat())
            return responses.pop(0)

        super().__init__(reply)


@pytest.mark.parametrize(
    "case", ["rules_denied", "rules_unclear", "challenged", "earlier_429", "excluded"]
)
async def test_no_second_get_after_refusal_or_interstitial(
    pairs: ModuleType, tmp_path: Path, case: str
) -> None:
    row = result()
    item = visit()
    if case == "rules_denied":
        item = visit(rules="User-agent: *\nDisallow: /")
    elif case == "rules_unclear":
        item = visit(code=403)
    elif case == "challenged":
        item = visit(html="<title>Just a moment...</title>")
    elif case == "earlier_429":
        row["status"].insert(0, 429)
    else:
        row["end"] = "excluded"
    observed = await pairs.visit.observe(
        item,
        row,
        pairs.follow.FollowupPace(tmp_path),
        None,
        transport_factory=lambda _: pytest.fail("unexpected request"),
    )
    assert observed is None and row["dispatch"] == []


async def test_browser_callbacks_obey_rules_pacing_stop_and_visitor_identity(
    pairs: ModuleType, tmp_path: Path
) -> None:
    transport = LocalTransport(
        [
            httpx.Response(
                200, text=HTML, headers={"content-type": "text/html", "set-cookie": "id=secret"}
            )
        ]
    )
    row = result()
    started = asyncio.get_running_loop().time()

    class Observer:
        async def observe(self, page: Any, fetch: Any, *, max_assets: int) -> dict[str, Any]:
            assert page.requested_url == ROOT and max_assets == 3
            assert await fetch(ROOT + "early.js") is None
            assert (await fetch(ROOT)).status_code == 200
            assert await fetch(ROOT + "private/key.js") is None
            assert await fetch("https://other.example.org/asset.js") is None
            (tmp_path / "STOP").touch()
            assert await fetch(ROOT + "late.js") is None
            return {"mode": "test"}

    item = visit(rules=POLICY + "\nCrawl-delay: 19")
    rendered = await pairs.visit.observe(
        item,
        row,
        pairs.follow.FollowupPace(tmp_path),
        Observer(),
        transport_factory=lambda _: transport,
    )
    assert rendered["mode"] == "test" and transport.next_host >= started + 19
    assert rendered["crawler_sha256"] == item["requests"][-1]["sha256"]
    assert rendered["crawler_at"] == item["requests"][-1]["at"]
    assert len(transport.calls) == len(row["dispatch"]) == 1 and row["status"] == [200, 200, 200]
    assert transport.calls[0].headers["User-Agent"] == pairs.UA


async def test_static_scores_never_invent_a_render_or_reuse_saved_replays(
    pairs: ModuleType,
) -> None:
    row = await pairs.visit.score(SAMPLE, visit(rules="", code=404))
    assert len(row["cells"]) == 37 and row["rules_known"]
    assert row["cells"]["agent.webmcp_runtime"]["status"] == "not_attempted"
    assert row["cells"]["agent.tollbit_gateway"]["status"] == "not_attempted"
    assert "browser" not in row and row["source"] == "paired"
    item = visit()
    doc = item["requests"][-1]
    partial = await pairs.visit.score(
        SAMPLE,
        item,
        dict(
            mode="guarded_chromium",
            crawler_sha256=doc["sha256"],
            crawler_at=doc["at"],
            complete=False,
            visible={"login": True},
            webmcp=dict(supported=True, registered=0, complete=False),
        ),
    )
    assert partial["cells"]["agent.webmcp_runtime"]["status"] == "unknown"
    assert partial["cells"]["human.rendered_gates"]["status"] == "partial"


async def test_enhanced_only_runs_after_the_trial_in_unclaimed_slots(
    pairs: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    with pytest.raises(SystemExit, match="--enhanced requires"):
        await pairs.run(0, remaining=True, finish=True, enhanced=True)
    with pytest.raises(SystemExit, match="--enhanced requires"):
        await pairs.run(50, remaining=True, reader=True, enhanced=True)
    queue = {f"site{n}.org": "connection" for n in range(271)}
    rows = {host: dict(result(), host=host) for host in queue}
    monkeypatch.setattr(pairs, "OUT", tmp_path / "pairs")
    monkeypatch.setattr(pairs.runner.first_wave, "OUT", tmp_path)
    monkeypatch.setattr(pairs, "plan", lambda: ({HOST: dict(SAMPLE, url=ROOT)}, queue))
    monkeypatch.setattr(pairs, "expansion", lambda q: q)
    monkeypatch.setattr(pairs, "load", lambda _: rows)
    monkeypatch.setattr(pairs, "PairedBrowser", lambda **kw: pytest.fail("no new visits"))
    await pairs.run(0, remaining=True, finish=True, reader=True, enhanced=True)
    assert not list(pairs.OUT.glob("*.json.gz"))

    async def collect(
        target: Any, group: str, pace: Any, browser: Any, **options: Any
    ) -> dict[str, Any]:
        assert target["host"] == HOST
        assert browser.asset_policy == options["desktop"].asset_policy == "critical"
        assert not options["trial"] and options["reuse"] and options["max_assets"] == 6
        return result()

    async def report(enabled: bool) -> None:
        assert enabled

    queue[HOST] = "connection"
    monkeypatch.setattr(pairs, "trial_hosts", lambda _: set())
    monkeypatch.setattr(pairs, "PairedBrowser", lambda **kw: nullcontext(SimpleNamespace(**kw)))
    monkeypatch.setattr(pairs, "collect_one", collect)
    monkeypatch.setattr(import_module("scripts.pilot_update"), "report", report)
    await pairs.run(0, remaining=True, finish=True, reader=True, enhanced=True)
    assert list(pairs.OUT.glob("*.json.gz")) == [pairs.OUT / f"{HOST}.json.gz"]


@pytest.mark.parametrize("policy", ["fifo", "critical", "site"])
async def test_reader_methods_remain_separate_even_on_refusal(
    pairs: ModuleType, monkeypatch: pytest.MonkeyPatch, policy: str
) -> None:
    async def refused(host: str, stage: str, pace: Any, **options: Any) -> dict[str, Any]:
        source = visit(rules="Forbidden", code=403)
        source.update(end="rules_unknown", requests=source["requests"][:1])
        options["captures"].append(source)
        return dict(host=host, end="rules_unknown", status=[403], observations=[], dispatch=[])

    monkeypatch.setattr(pairs.runner, "recover", refused)
    observer = SimpleNamespace(asset_policy=policy)
    row = await pairs.collect_one(
        dict(SAMPLE, url=ROOT),
        "connection",
        object(),
        observer,
        reuse=True,
        max_assets=6,
        trial=False,
        desktop=observer,
    )
    assert row["pair"] is None
    if policy in {"critical", "site"}:
        assert row["reader_method"] == row["measurement"]["reader_method"] == f"{policy}-v3"
        assert "reader_run" not in row
        with pytest.raises(ValueError, match="outside the original trial"):
            await pairs.collect_one(
                dict(SAMPLE, url=ROOT),
                "connection",
                object(),
                observer,
                reuse=True,
                max_assets=6,
                trial=True,
                desktop=observer,
            )
    else:
        assert row["reader_run"] and "reader_method" not in row


async def test_sibling_does_not_inherit_home_permission_or_change_hosts_after_denial(
    pairs: ModuleType, tmp_path: Path
) -> None:
    first = "https://static.example.org/"
    urls = [first + "private/app.js", "https://cdn.example.org/next.js", "https://example.net/a.js"]
    html = HTML + "".join(f'<script src="{url}"></script>' for url in urls)
    transport = LocalTransport([httpx.Response(200, text=POLICY)])

    class Observer:
        async def observe(self, page: Any, fetch: Any, **options: Any) -> dict[str, Any]:
            assert await fetch(ROOT) is page
            if options.get("expanded_assets"):
                for url in [*urls, urls[0]]:
                    assert await fetch(url) is None
            return dict(complete=False)

    row = result()
    await pairs.visit.observe(
        visit(html=html),
        row,
        pairs.follow.FollowupPace(tmp_path),
        Observer(),
        transport_factory=lambda _: transport,
        reuse=True,
        study={"trial": True},
    )
    assert [str(r.url) for r in transport.calls] == [first + "robots.txt"]
    assert row["status"] == [200, 200, 200]


@pytest.mark.parametrize("allowed", [True, False])
async def test_typed_selection_replays_the_same_permitted_candidate(
    pairs: ModuleType, tmp_path: Path, allowed: bool
) -> None:
    html = HTML + '<a href="/products/shirt-blue">Shirt</a>'
    item = visit(html=html, rules=POLICY if allowed else POLICY + "\nDisallow: /products/")
    transport = LocalTransport(
        [httpx.Response(200, text="<main>Shirt</main>", headers={"content-type": "text/html"})]
    )

    class Observer:
        asset_policy = "critical"

        async def observe(self, page: Any, fetch: Any, **options: Any) -> dict[str, Any]:
            return dict(
                complete=False,
                visible={},
                webmcp=dict(supported=True, registered=0, complete=False),
            )

    study = dict(selection_version=3, trial=False)
    pair = await pairs.visit.observe(
        item,
        result(),
        pairs.follow.FollowupPace(tmp_path),
        Observer(),
        transport_factory=lambda _: transport,
        reuse=True,
        max_assets=6,
        study=study,
        desktop=Observer(),
    )
    row = await pairs.visit.score(SAMPLE, item, pair, study=study)
    assert [r.url.path for r in transport.calls] == (["/products/shirt-blue"] if allowed else [])
    assert row["selection"]["version"] == 3 and row["selection"]["kind"] == "product"
    assert row["selection"]["permitted"] is allowed and ("work" in row) is allowed
    assert len(row["cells"]) == 37


async def test_critical_pair_scopes_second_view_to_first_view_files(
    pairs: ModuleType, tmp_path: Path
) -> None:
    html = HTML + '<script src="/one.js"></script><script src="/two.js"></script>'
    transport = LocalTransport([httpx.Response(200, text="void 0")])

    class Observer:
        asset_policy = "critical"

        async def observe(self, page: Any, fetch: Any, **options: Any) -> dict[str, Any]:
            assert options == {"max_assets": 6, "expanded_assets": True}
            assert await fetch(ROOT) is page
            assert (await fetch(ROOT + "one.js")).status_code == 200
            if self is desktop:
                assert await fetch(ROOT + "two.js") is None
            return dict(complete=False, text_sha256="transient")

    desktop = Observer()
    pair = await pairs.visit.observe(
        visit(html=html),
        result(),
        pairs.follow.FollowupPace(tmp_path),
        Observer(),
        transport_factory=lambda _: transport,
        reuse=True,
        max_assets=6,
        study={"trial": False, "selection_version": 2},
        desktop=desktop,
    )
    assert [r.url.path for r in transport.calls] == ["/one.js"]
    assert pair["desktop"]["same_text"] and "transient" not in json.dumps(pair)


async def test_origin_variant_is_neither_reused_nor_retried(
    pairs: ModuleType, tmp_path: Path
) -> None:
    asset = "https://static.example.org/app.js"
    transport = LocalTransport(
        [httpx.Response(200, text=POLICY), httpx.Response(200, text="module")]
    )

    class Observer:
        async def observe(self, page: Any, fetch: Any, **options: Any) -> dict[str, Any]:
            if options.get("expanded_assets"):
                assert await fetch(asset, asset_origin="https://other.example.org") is None
                first = await fetch(asset, asset_origin=ROOT.rstrip("/"))
                assert (
                    first is not None and await fetch(asset, asset_origin=ROOT.rstrip("/")) is first
                )
                assert await fetch(asset) is None
            return dict(complete=False)

    await pairs.visit.observe(
        visit(html=HTML + f'<script src="{asset}"></script>'),
        result(),
        pairs.follow.FollowupPace(tmp_path),
        Observer(),
        transport_factory=lambda _: transport,
        reuse=True,
        study={"trial": True},
    )
    assert [r.headers.get("origin") for r in transport.calls] == [None, ROOT.rstrip("/")]


@pytest.mark.parametrize("rules", [POLICY, "User-agent: *\nDisallow: /", "<html>Oops</html>"])
async def test_priority_sibling_has_its_own_policy_and_a_shared_network_budget(
    pairs: ModuleType, tmp_path: Path, rules: str
) -> None:
    sibling = "https://assets-cdn.example.org/"
    entry = sibling + "app.mjs?dpl=" + "a" * 40
    other = "https://static.example.org/early.js"
    scripts = [ROOT + f"{i}.js" for i in range(5)]
    html = HTML + "".join(f'<script src="{u}"></script>' for u in [other, *scripts])
    html += f'<script type="module" src="{entry}"></script>'
    transport = LocalTransport(
        [
            *(httpx.Response(200, text="void 0") for _ in range(4)),
            httpx.Response(200, text=rules),
            httpx.Response(200, text="module"),
        ]
    )

    class Observer:
        asset_policy = "site"

        async def observe(self, page: Any, fetch: Any, **options: Any) -> dict[str, Any]:
            assert options == {"max_assets": 6, "expanded_assets": True}
            assert await fetch(ROOT) is page
            assert await fetch(other) is None
            for script in scripts[:4]:
                assert await fetch(script)
            assert await fetch(scripts[4]) is None
            response = await fetch(entry, asset_origin=ROOT.rstrip("/"))
            assert (response is not None) == (rules == POLICY)
            return dict(complete=False)

    await pairs.visit.observe(
        visit(html=html),
        result(),
        pairs.follow.FollowupPace(tmp_path),
        Observer(),
        transport_factory=lambda _: transport,
        reuse=True,
        max_assets=6,
        study={"trial": False},
        desktop=Observer(),
    )
    expected = [*scripts[:4], sibling + "robots.txt"]
    if rules == POLICY:
        expected.append(entry)
    assert [str(req.url) for req in transport.calls] == expected
    assert all(
        "cookie" not in req.headers and "referer" not in req.headers for req in transport.calls
    )


@pytest.mark.skipif(os.getenv("WOI_CHROME_TESTS") != "1", reason="requires installed Chrome")
async def test_site_pair_executes_declared_module_without_a_second_download(
    pairs: ModuleType, tmp_path: Path
) -> None:
    sibling = "https://assets-cdn.example.org/"
    entry = sibling + "dist/%5Bslug%5D/app.mjs?dpl=" + "c" * 40
    html = HTML + f'<script type="module" src="{entry}"></script>'
    js = """document.querySelector('p').textContent='Updated';
        document.body.insertAdjacentHTML('beforeend', '<aside id="paywall">Subscribe</aside>');"""
    transport = LocalTransport(
        [
            httpx.Response(200, text=POLICY),
            httpx.Response(
                200,
                text=js,
                headers={
                    "content-type": "text/javascript",
                    "access-control-allow-origin": ROOT.rstrip("/"),
                },
            ),
        ]
    )
    async with (
        pairs.PairedBrowser(asset_policy="site", compare_text=True, settle_ms=50) as browser,
        pairs.PairedBrowser(
            asset_policy="site", desktop=True, compare_text=True, settle_ms=50
        ) as desktop,
    ):
        pair = await pairs.visit.observe(
            visit(html=html),
            result(),
            pairs.follow.FollowupPace(tmp_path),
            browser,
            transport_factory=lambda _: transport,
            reuse=True,
            max_assets=6,
            study={"trial": False},
            desktop=desktop,
        )
    assert [str(req.url) for req in transport.calls] == [sibling + "robots.txt", entry]
    assert pair["desktop"]["same_text"]
    for view in (pair, pair["desktop"]):
        assert view["complete"] and view["served_assets"] == 1
        assert view["visible"]["paywall"] and view["browser_prose"] == "changed"


@pytest.mark.skipif(os.getenv("WOI_CHROME_TESTS") != "1", reason="requires installed Chrome")
async def test_desktop_uses_same_visit_and_sees_late_gate(
    pairs: ModuleType, tmp_path: Path
) -> None:
    html = (
        HTML
        + """<script src="/app.js"></script>
        <h2><a href="/news/how-a-local-river-changed">River</a></h2>"""
    )
    script = """
        if (navigator.onLine) {
          setTimeout(() => document.body.insertAdjacentHTML(
            'beforeend','<aside id="paywall">Subscribe</aside>'), 500);
          fetch('/not-permitted').catch(() => {});
        }
    """
    work = "<article><p>A story.</p></article><script src='/private.js'></script>"
    transport = LocalTransport(
        [
            httpx.Response(200, text=script, headers={"content-type": "text/javascript"}),
            httpx.Response(200, text=work, headers={"content-type": "text/html"}),
        ]
    )
    study: dict[str, Any] = {"trial": False, "selection_version": 2}
    async with (
        pairs.PairedBrowser(user_agent=pairs.UA, settle_ms=50, compare_text=True) as browser,
        pairs.PairedBrowser(desktop=True, settle_ms=50, compare_text=True) as desktop,
    ):
        pair = await pairs.visit.observe(
            visit(html=html),
            result(),
            pairs.follow.FollowupPace(tmp_path),
            browser,
            transport_factory=lambda _: transport,
            reuse=True,
            max_assets=6,
            study=study,
            desktop=desktop,
        )
    assert [r.url.path for r in transport.calls] == ["/app.js", "/news/how-a-local-river-changed"]
    assert all(r.headers["user-agent"] == pairs.UA for r in transport.calls)
    assert not pair["visible"]["paywall"] and pair["desktop"]["visible"]["paywall"]
    assert pair["desktop"]["same_text"] is False
    assert not pair["desktop"]["settled"] and not pair["desktop"]["complete"]
    assert pair["desktop"]["served_assets"] == pair["served_assets"] == 1
    assert pair["desktop_work"]["agent"]["paragraphs"] == 1
    assert not pair["desktop_work"]["complete"]
    assert "text_sha256" not in json.dumps(pair) and "A story." not in json.dumps(pair)


async def test_pair_rejects_other_hosts_or_stale_evidence(
    pairs: ModuleType, tmp_path: Path
) -> None:
    item = visit()
    doc = item["requests"][-1]
    for wrong in (
        {"crawler_sha256": "bad", "crawler_at": doc["at"]},
        {"crawler_sha256": doc["sha256"], "crawler_at": "2026-01-01T00:00:00Z"},
    ):
        with pytest.raises(ValueError, match="crawler receipt"):
            await pairs.visit.score(SAMPLE, item, wrong)
    with pytest.raises(ValueError, match="paired origin"):
        await pairs.visit.observe(
            item,
            {**result(), "host": "example.net"},
            pairs.follow.FollowupPace(tmp_path),
            None,
            transport_factory=lambda _: pytest.fail("unexpected request"),
        )


@pytest.mark.skipif(os.getenv("WOI_BROWSER_TESTS") != "1", reason="opt-in Chromium")
async def test_only_expanded_module_receives_public_origin(
    pairs: ModuleType, tmp_path: Path
) -> None:
    sibling = "https://static.example.org/"
    origin = ROOT.rstrip("/")
    html = HTML + f'<script type="module" src="{sibling}app.mjs"></script>'
    seen = []

    def respond(request: httpx.Request) -> httpx.Response:
        sent = request.headers.get("origin")
        seen.append((str(request.url), sent, request.headers.get("cookie")))
        if request.url.path == "/robots.txt":
            return httpx.Response(200, text=POLICY, headers={"set-cookie": "id=private"})
        headers = {"content-type": "text/javascript"}
        if sent == origin:
            headers["access-control-allow-origin"] = sent
        return httpx.Response(
            200, text="document.querySelector('p').textContent='After'", headers=headers
        )

    transport = LocalTransport([])
    transport.handler = respond
    async with pairs.PairedBrowser(settle_ms=50) as browser:
        pair = await pairs.visit.observe(
            visit(html=html),
            result(),
            pairs.follow.FollowupPace(tmp_path),
            browser,
            transport_factory=lambda _: transport,
            reuse=True,
            study={"trial": True},
        )
    assert seen == [(sibling + "robots.txt", None, None), (sibling + "app.mjs", origin, None)]
    assert (
        pair["complete"] and not pair["control"]["complete"] and pair["browser_prose"] == "changed"
    )


@pytest.mark.skipif(os.getenv("WOI_BROWSER_TESTS") != "1", reason="opt-in Chromium")
@pytest.mark.parametrize("sibling_status", [200, 403, 429])
async def test_comparison_uses_one_document_and_separate_sibling_rules(
    pairs: ModuleType, tmp_path: Path, sibling_status: int
) -> None:
    sibling = "https://static.example.org/"
    story = "news/how-a-local-river-changed"
    html = (
        HTML
        + '<script src="/old.js"></script>'
        + f'<script src="{sibling}app.js"></script>'
        + f'<h2><a href="/{story}">A river</a></h2>'
    )
    js = {"content-type": "text/javascript"}
    responses = [
        httpx.Response(200, text="window.works=true", headers=js),
        httpx.Response(sibling_status, text=POLICY, headers={"content-type": "text/plain"}),
    ]
    if sibling_status == 200:
        responses.extend(
            [
                httpx.Response(
                    200, text="document.querySelector('p').textContent='Changed'", headers=js
                ),
                httpx.Response(
                    200,
                    text="<article><p>A river</p></article>",
                    headers={"content-type": "text/html"},
                ),
            ]
        )
    transport = LocalTransport(responses)
    row, item = result(), visit(html=html)
    study: dict[str, Any] = {"trial": True, "selection_version": 2}
    async with pairs.PairedBrowser(user_agent=pairs.UA, settle_ms=30) as browser:
        pair = await pairs.visit.observe(
            item,
            row,
            pairs.follow.FollowupPace(tmp_path),
            browser,
            reuse=True,
            study=study,
            transport_factory=lambda _: transport,
        )
    events = [str(req.url) for req in transport.calls]
    assert all("origin" not in r.headers for r in transport.calls)
    assert events[:2] == [ROOT + "old.js", sibling + "robots.txt"]
    assert events.count(ROOT + "old.js") == 1 and ROOT not in events
    scored = await pairs.visit.score(SAMPLE, item, pair, study=study)
    if sibling_status == 200:
        assert not pair["control"]["complete"] and pair["complete"]
        assert pair["browser_prose"] == "changed"
        assert events[2:] == [sibling + "app.js", ROOT + story]
        assert scored["work"]["page_outcome"] == "html" and scored["selection"]["version"] == 2
    else:
        assert len(events) == 2 and not pair["complete"] and "work" not in scored


@pytest.mark.skipif(os.getenv("WOI_BROWSER_TESTS") != "1", reason="opt-in Chromium")
@pytest.mark.parametrize("denied", [False, True])
async def test_combined_browser_and_score(pairs: ModuleType, tmp_path: Path, denied: bool) -> None:
    fresh = HTML + "<script src=/app.js></script>"
    responses = [
        httpx.Response(
            403 if denied else 200,
            text=fresh,
            headers={"content-type": "text/html", "set-cookie": "id=secret"},
        ),
        httpx.Response(
            200,
            text="document.querySelector('p').textContent='Changed';",
            headers={"content-type": "text/javascript"},
        ),
    ]
    transport = LocalTransport(responses)
    row = result()
    capture = visit()
    async with pairs.PairedBrowser(user_agent=pairs.UA, settle_ms=30) as browser:
        pair = await pairs.visit.observe(
            capture,
            row,
            pairs.follow.FollowupPace(tmp_path),
            browser,
            transport_factory=lambda _: transport,
        )
    scored = await pairs.visit.score(SAMPLE, capture, pair)
    assert scored["page_status"] == 200 and scored["outcome"] == "html"
    assert all(
        "cookie" not in r.headers and "authorization" not in r.headers for r in transport.calls
    )
    assert "secret" not in json.dumps([pair, scored, row])
    difference = scored["cells"]["crawler.browser_http_difference"]
    if denied:
        assert pair["status"] == 403 and row["status"] == [200, 200, 403]
        assert difference["status"] == "error"
        assert [str(r.url) for r in transport.calls] == [ROOT]
    else:
        assert [str(r.url) for r in transport.calls] == [ROOT, ROOT + "app.js"]
        assert pair["complete"] and pair["browser_prose"] == "changed"
        assert difference["status"] == "observed" and difference["value"]["prose"] == "changed"
        assert scored["cells"]["agent.webmcp_runtime"]["status"] == "no_evidence"


@pytest.mark.skipif(os.getenv("WOI_BROWSER_TESTS") != "1", reason="opt-in Chromium")
async def test_one_document_render_does_not_claim_a_second_request(
    pairs: ModuleType, tmp_path: Path
) -> None:
    capture = visit(html=HTML + "<script src=/app.js></script>")
    transport = LocalTransport(
        [
            httpx.Response(
                200,
                text="document.querySelector('p').textContent='Updated';",
                headers={"content-type": "text/javascript"},
            )
        ]
    )
    row = result()
    async with pairs.PairedBrowser(user_agent=pairs.UA, settle_ms=30) as browser:
        pair = await pairs.visit.observe(
            capture,
            row,
            pairs.follow.FollowupPace(tmp_path),
            browser,
            reuse=True,
            max_assets=6,
            transport_factory=lambda _: transport,
        )
    assert [str(r.url) for r in transport.calls] == [ROOT + "app.js"]
    assert row["status"] == [200, 200, 200]
    assert pair["mode"] == "saved_chromium" and "same_body" not in pair
    assert pair["asset_limit"] == 6 and pair["browser_prose"] == "changed"
    assert (await pairs.visit.score(SAMPLE, capture, pair))["browser"]["complete"]


@pytest.mark.skipif(os.getenv("WOI_BROWSER_TESTS") != "1", reason="opt-in Chromium")
@pytest.mark.parametrize("size", [5_000, 70_000])
async def test_long_security_policy_enforced_or_render_stopped(
    pairs: ModuleType, tmp_path: Path, size: int
) -> None:
    policy = "img-src " + "https://static.invalid " * (size // 23) + "; script-src 'none'"
    document = HTML + "<script>document.querySelector('p').remove()</script>"
    transport = LocalTransport(
        [httpx.Response(200, html=document, headers={"content-security-policy": policy})]
    )
    async with pairs.PairedBrowser(user_agent=pairs.UA, settle_ms=30) as browser:
        pair = await pairs.visit.observe(
            visit(),
            result(),
            pairs.follow.FollowupPace(tmp_path),
            browser,
            transport_factory=lambda _: transport,
        )
    assert "static.invalid" not in json.dumps(pair)
    if size == 5_000:
        assert pair["agent"]["paragraphs"] == 1 and pair["blocked"]["csp"]
    else:
        assert pair["outcome"] == "incomplete_security_policy" and "agent" not in pair


async def test_landing_only_pair_does_not_follow_a_work(pairs: ModuleType, tmp_path: Path) -> None:
    html = HTML + '<a href="/products/shirt-blue">Shirt</a>'
    transport = LocalTransport([])
    study = dict(selection_version=3, trial=False, landing_only=True)

    class Observer:
        asset_policy = "site"

        async def observe(self, page: Any, fetch: Any, **options: Any) -> dict[str, Any]:
            assert await fetch(ROOT) is page
            return dict(complete=True, text_sha256="same")

    pair = await pairs.visit.observe(
        visit(html=html),
        result(),
        pairs.follow.FollowupPace(tmp_path),
        Observer(),
        transport_factory=lambda _: transport,
        reuse=True,
        max_assets=6,
        study=study,
        desktop=Observer(),
    )
    assert not transport.calls and "work" not in study and pair["desktop"]["same_text"]


CDN = "https://cdnjs.cloudflare.com"
ENTRY = CDN + "/ajax/libs/jquery/3.7.1/jquery.min.js"


async def test_reviewed_finish_never_opens_unlisted_hosts_or_reclaims_work(
    pairs: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    path = tmp_path / "review.json"
    with pytest.raises(SystemExit, match="--reviewed-assets requires"):
        await pairs.run(0, remaining=True, finish=True, reader=True, reviewed_assets=path)

    queue = {f"site{n}.org": "connection" for n in range(271)}
    rows = {h: dict(result(), host=h) for h in queue}
    queue.update({HOST: "connection", "second.org": "connection", "next.org": "connection"})
    targets = {h: dict(SAMPLE, host=h, url=f"https://{h}/") for h in queue}
    monkeypatch.setattr(pairs, "OUT", tmp_path / "pairs")
    monkeypatch.setattr(pairs.runner.first_wave, "OUT", tmp_path)
    monkeypatch.setattr(pairs, "plan", lambda: (targets, queue))
    monkeypatch.setattr(pairs, "expansion", lambda q: q)
    monkeypatch.setattr(pairs, "load", lambda _: rows)
    monkeypatch.setattr(pairs, "trial_hosts", lambda _: set())
    monkeypatch.setattr(pairs, "PairedBrowser", lambda **kw: pytest.fail("unexpected browser"))
    options = dict(remaining=True, finish=True, reader=True, enhanced=True, reviewed_assets=path)
    pins = {ENTRY: hashlib.sha256(b"void 0").hexdigest()}
    for host in ("outside.org", "next.org"):
        path.write_text(json.dumps({f"https://{host}": pins}))
        with pytest.raises(SystemExit, match=r"roster|consecutive"):
            await pairs.run(0, **options)
    assert not list(pairs.OUT.glob("*.json.gz"))

    transport = LocalTransport(
        [httpx.Response(200, text=POLICY), httpx.Response(200, text="void 0")]
    )
    loaded = []

    async def render(page: Any, fetch: Any, **kw: Any) -> dict[str, Any]:
        assert kw == dict(max_assets=6, expanded_assets=True)
        assert await fetch(ROOT) is page
        assert (await fetch(ENTRY)).text == "void 0"
        return dict(complete=False)

    def browser(**kw: Any) -> Any:
        assert kw["asset_policy"] == "reviewed"
        assert kw["external_assets"].for_page(ROOT) == pins
        loaded.append(kw["external_assets"])
        return nullcontext(SimpleNamespace(**kw, observe=render))

    async def recover(host: str, stage: str, pace: Any, **options: Any) -> dict[str, Any]:
        if host == "second.org":
            assert HOST in rows  # Finish one publisher before checking the same CDN again.
            return dict(result(), host=host, observations=[], end="opt_out", status=[])
        await asyncio.sleep(0)
        assert host == HOST and options["max_hops"] == 0 and options["entry"] == ROOT
        markup = HTML + f'<script src="{ENTRY}"></script><a href="/products/blue-shirt">Shirt</a>'
        options["captures"].append(visit(html=markup))
        return dict(result(), observations=[])

    observe = pairs.visit.observe

    async def guarded(*args: Any, **kw: Any) -> Any:
        assert kw["study"]["landing_only"]
        return await observe(*args, **kw, transport_factory=lambda _: transport)

    async def report(enabled: bool) -> None:
        assert enabled and set(queue) - rows.keys() == {"next.org"}

    monkeypatch.setattr(pairs, "PairedBrowser", browser)
    monkeypatch.setattr(pairs.runner, "recover", recover)
    monkeypatch.setattr(pairs.visit, "observe", guarded)
    monkeypatch.setattr(import_module("scripts.pilot_update"), "report", report)
    path.write_text(json.dumps({f"https://{h}": pins for h in ("site270.org", HOST, "second.org")}))
    await pairs.run(0, **options)
    await pairs.run(0, **options)  # a restart must be a no-op
    assert len(loaded) == 2 and loaded[0] is loaded[1]
    assert [str(req.url) for req in transport.calls] == [CDN + "/robots.txt", ENTRY]
    assert (
        rows[HOST]["measurement"]["reader_method"] == rows[HOST]["reader_method"] == "reviewed-v3"
    )
    assert {p.name for p in pairs.OUT.glob("*.json.gz")} == {
        f"{HOST}.json.gz",
        "second.org.json.gz",
    }


async def test_reviewed_visit_cannot_request_another_origin_or_mix_pins(
    pairs: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(pairs.runner, "recover", lambda *a, **kw: pytest.fail("unexpected visit"))

    def observer(origin: str, pin: str) -> SimpleNamespace:
        manifest = pairs.external.ExternalAssets({origin: {ENTRY: pin * 64}})
        return SimpleNamespace(asset_policy="reviewed", external_assets=manifest)

    home = observer(ROOT.rstrip("/"), "a")
    wrong = observer("https://example.org", "a")
    for first, second in ((home, observer(ROOT.rstrip("/"), "b")), (wrong, wrong)):
        with pytest.raises(ValueError, match="exact landing"):
            await pairs.collect_one(
                dict(SAMPLE, url=ROOT),
                "connection",
                object(),
                first,
                desktop=second,
                reuse=True,
                trial=False,
                max_assets=6,
            )


@pytest.mark.parametrize("case", ["redirects", "retries", "different_review"])
async def test_reviewed_pair_refuses_unsafe_setup_before_dispatch(
    pairs: ModuleType, case: str
) -> None:
    manifest = import_module("scripts.pilot_external_assets").ExternalAssets

    def observer(pin: str) -> SimpleNamespace:
        return SimpleNamespace(
            asset_policy="reviewed", external_assets=manifest({ROOT.rstrip("/"): {ENTRY: pin * 64}})
        )

    client = SimpleNamespace(
        config=replace(
            pairs.CONFIG,
            max_redirects=int(case == "redirects"),
            transient_retry_limit=int(case == "retries"),
        )
    )
    with pytest.raises(ValueError, match="reviewed"):
        await pairs.visit.pilot_fidelity.compare(
            None,
            None,
            observer("a"),
            client,
            lambda: True,
            [],
            desktop=observer("b" if case == "different_review" else "a"),
        )


@pytest.mark.parametrize("rules", [POLICY, "User-agent: *\nDisallow: /ajax/", "<html>Oops</html>"])
async def test_reviewed_cdn_requires_own_policy_and_shared_budget(
    pairs: ModuleType, tmp_path: Path, rules: str
) -> None:
    other = ENTRY.replace("jquery.min.js", "other.css")
    files = [ROOT + f"{i}.js" for i in range(5)]
    html = HTML + "".join(f'<script src="{u}"></script>' for u in [ENTRY, *files])
    manifest = import_module("scripts.pilot_external_assets").ExternalAssets(
        {ROOT.rstrip("/"): {ENTRY: "a" * 64, other: "b" * 64}}
    )
    transport = LocalTransport(
        [
            httpx.Response(200, text=rules, headers={"set-cookie": "visitor=secret"}),
            *(httpx.Response(200, text="void 0") for _ in range(5)),
        ]
    )

    class Observer:
        asset_policy = "reviewed"
        external_assets = manifest

        async def observe(self, page: Any, fetch: Any, **kw: Any) -> dict[str, Any]:
            assert await fetch(ROOT) is page
            assert await fetch(other) is None  # reviewed but absent from HTML
            assert await fetch(ENTRY, asset_origin="https://unrelated.org") is None
            response = await fetch(ENTRY, asset_origin=ROOT.rstrip("/"))
            assert (response is not None) == (rules == POLICY)
            assert await fetch(other + "?session=private") is None
            assert await fetch(CDN + "/unlisted.css") is None
            assert await fetch("https://static.example.org/other.js") is None
            for url in files[:4]:
                assert await fetch(url)
            assert (await fetch(files[-1]) is None) == (rules == POLICY)
            return dict(complete=False)

    await pairs.visit.observe(
        visit(html=html),
        result(),
        pairs.follow.FollowupPace(tmp_path),
        Observer(),
        transport_factory=lambda _: transport,
        reuse=True,
        max_assets=6,
        study={"trial": False, "landing_only": True},
        desktop=Observer(),
    )
    expected = [CDN + "/robots.txt", *([ENTRY, *files[:4]] if rules == POLICY else files)]
    assert [str(req.url) for req in transport.calls] == expected
    for req in transport.calls:
        assert req.headers["user-agent"] == pairs.UA
        assert not {"cookie", "authorization", "origin", "referer"}.intersection(req.headers)


@pytest.mark.skipif(os.getenv("WOI_CHROME_TESTS") != "1", reason="requires installed Chrome")
async def test_real_engines_only_execute_the_exact_reviewed_cdn_bytes(
    pairs: ModuleType, tmp_path: Path
) -> None:
    html = HTML + f'<script type="module" src="{ENTRY}"></script>'
    js = """document.querySelector('p').textContent='Updated';
        document.body.insertAdjacentHTML('beforeend', '<aside id="paywall">Subscribe</aside>');"""
    manifest = import_module("scripts.pilot_external_assets").ExternalAssets(
        {ROOT.rstrip("/"): {ENTRY: hashlib.sha256(js.encode()).hexdigest()}}
    )
    options = dict(
        asset_policy="reviewed", external_assets=manifest, compare_text=True, settle_ms=50
    )
    async with (
        pairs.PairedBrowser(**options) as browser,
        pairs.PairedBrowser(**options, desktop=True) as desktop,
    ):
        for case in ("correct", "altered", "same_site_only", "missing_cors", "not_in_markup"):
            headers = {"content-type": "text/javascript"}
            if case != "missing_cors":
                headers["access-control-allow-origin"] = "*"
            if case == "same_site_only":
                headers["cross-origin-resource-policy"] = "same-site"
            transport = LocalTransport(
                [
                    httpx.Response(200, text=POLICY),
                    httpx.Response(
                        200, text=js + (" " if case == "altered" else ""), headers=headers
                    ),
                ]
            )
            markup = html
            if case == "not_in_markup":
                markup = (
                    HTML
                    + f"""<script>let s=document.createElement('script');
                s.src="{ENTRY}"; document.head.append(s)</script>"""
                )
            pair = await pairs.visit.observe(
                visit(html=markup),
                result(),
                pairs.follow.FollowupPace(tmp_path),
                browser,
                transport_factory=lambda _, transport=transport: transport,
                reuse=True,
                max_assets=6,
                study={"trial": False, "landing_only": True},
                desktop=desktop,
            )
            expected = [] if case == "not_in_markup" else [CDN + "/robots.txt", ENTRY]
            assert [str(req.url) for req in transport.calls] == expected
            assert pair["desktop"]["same_text"]
            for view in (pair, pair["desktop"]):
                assert view["complete"] == (case == "correct"), (case, view)
                assert view["visible"]["paywall"] == (case == "correct")
                assert view["browser_prose"] == ("changed" if case == "correct" else "unchanged")
                assert view["external_declared"] == int(case != "not_in_markup")
                assert view["external_served"] == int(case in {"correct", "missing_cors"})
                assert ("asset_integrity" in view["incomplete_reasons"]) == (case == "altered")
