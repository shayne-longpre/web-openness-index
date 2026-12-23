"""Stock Chrome vs. guarded Chromium on identical retained files. No live fallback."""

import argparse
import asyncio
import hashlib
import json
import re
from collections import Counter
from contextlib import asynccontextmanager, suppress
from urllib.parse import urlsplit

import httpx

from web_openness.client import BROWSER_POLICIES, SiteClient
from web_openness.config import ScanConfig
from web_openness.playwright_worker import MARKER_SELECTORS
from web_openness.reader_access import _read_with_paragraphs

if __package__:
    from . import paired_browser as paired
    from . import pilot_assets, pilot_sources
    from .wave_report import write
else:
    import paired_browser as paired
    import pilot_assets
    import pilot_sources
    from wave_report import write

OUT = pilot_sources.OUT / "reference.json"
BUDGET = pilot_sources.OUT / "reference-adapters.json"
COHORT = "90ff1757cceed899d4a6a1d87777a721480dcbbd4557d1e0a9694ab0f45600ec"


@asynccontextmanager
async def stock_browser():
    # No experimental WebMCP flag, no personal profile. Retain process-level network isolation.
    async with paired.chrome.SavedBrowser(channel="chrome") as engine:
        yield engine.browser


_SCREEN = """(() => {
    const spots = [];
    for (const p of document.querySelectorAll('article p, main p')) {
        if (!p.checkVisibility({opacityProperty:true, visibilityProperty:true})) continue;
        const r = p.getBoundingClientRect();
        const left = Math.max(0, r.left), right = Math.min(innerWidth, r.right);
        const top = Math.max(0, r.top), bottom = Math.min(innerHeight, r.bottom);
        if (left >= right || top >= bottom) continue;
        const hit = document.elementFromPoint((left+right)/2, (top+bottom)/2);
        if (hit) spots.push([p.innerText, p.contains(hit)]);
    }
    return {text: document.body?.innerText ?? '', spots,
        api: !!(document.modelContext ?? navigator.modelContext)?.registerTool};
})()"""


def _prose_match(page, rendered, spots=()):
    """Look for each static paragraph in order, using each occurrence at most once."""
    _, lines = _read_with_paragraphs(
        page.text, page.requested_url, max_chars=pilot_sources.crux_pilot.CONFIG.max_response_bytes
    )
    if not lines:
        return {}
    text = " " + " ".join(rendered.split()) + " "
    start = found = 0
    for line in lines:
        pos = text.find(" " + line + " ", start)
        if pos >= 0:
            found += 1
            start = pos + len(line) + 1
    matches = [hit for line, hit in spots if " ".join(line.split()) in lines]
    return dict(
        prose="all" if found == len(lines) else "some" if found else "none",
        on_screen=bool(matches),
        hit=any(matches),
    )


async def _notices(tab):
    """Use Playwright locators, independently of the collector's DOM script."""
    found = {}
    for key, selectors in MARKER_SELECTORS.items():
        locator = tab.locator(f":is({','.join(selectors)}):visible")
        if key == "login":
            credentials = locator.locator(
                'input:is([type=password],[autocomplete~="username" i]):enabled:visible'
            )
            buttons = locator.get_by_role(
                "button", name=re.compile(r"^(log|sign)[ -]?in( |$)", re.I)
            )
            found[key] = bool(await credentials.count() or await buttons.count())
        else:
            found[key] = bool(await locator.count())
    return found


async def _reference(browser, page, assets, settle_ms, *, inspect=None):
    """Use stock page policies and Playwright visibility, not the collector's injected CSP."""
    from playwright.async_api import Error

    home = page.requested_url
    served = False
    served_assets = 0
    missing = set()
    events = 0

    async def route(request_route):
        nonlocal served, served_assets, events
        req = request_route.request
        events += 1
        if events > paired.MAX_ROUTES:
            # Failed image fallback handlers can otherwise run until the deadline.
            with suppress(Error):
                await request_route.abort("blockedbyclient")
            if events == paired.MAX_ROUTES + 1:
                with suppress(Error):
                    await tab.close()
            return
        item = None
        if req.method == "GET":
            if req.resource_type == "document" and not served and req.url == home:
                served, item = True, page
            elif req.resource_type in paired.MIME:
                item = assets.get(req.url)
        try:
            if item is None:
                missing.add(req.resource_type)
                return await request_route.abort("blockedbyclient")
            headers = {
                k: v
                for k, v in item.headers.items()
                if k in BROWSER_POLICIES or k == "x-content-type-options"
            }
            if urlsplit(req.url).netloc != urlsplit(home).netloc:
                # Playwright otherwise inserts a CORS grant even when absent in the capture.
                headers.setdefault("access-control-allow-origin", "")
            headers["x-dns-prefetch-control"] = "off"
            await request_route.fulfill(
                headers=headers, content_type=item.headers["content-type"], body=item.body
            )
            served_assets += item is not page
        except Error:
            missing.add("route_error")

    async with (
        asyncio.timeout(12),
        await browser.new_context(
            offline=True, service_workers="block", accept_downloads=False
        ) as context,
    ):
        await context.route("**/*", route)
        tab = await context.new_page()
        tab.on("requestfailed", lambda req: missing.add(req.resource_type))
        await tab.goto(home, wait_until="load")
        await tab.wait_for_timeout(settle_ms)
        if not served or events > paired.MAX_ROUTES or tab.url.partition("#")[0] != home:
            return None
        session = await context.new_cdp_session(tab)
        frame = (await session.send("Page.getFrameTree"))["frameTree"]["frame"]["id"]
        world = await session.send("Page.createIsolatedWorld", {"frameId": frame})
        if inspect is not None:
            result = await inspect(session, world["executionContextId"], page.text)
            if not result or events > paired.MAX_ROUTES or tab.url.partition("#")[0] != home:
                return None
            result["active_missing"] = bool(missing - paired._IGNORED)
            result["script_errors"] = len(await tab.page_errors())
            result["served_assets"] = served_assets
            return result
        result = await session.send(
            "Runtime.evaluate",
            {
                "contextId": world["executionContextId"],
                "expression": _SCREEN,
                "returnByValue": True,
            },
        )
        if "exceptionDetails" in result:
            return None
        state = result["result"]["value"]
        visible = await _notices(tab)
        tools = await paired.chrome._webmcp(session, frame, state["api"], False)
        if events > paired.MAX_ROUTES:
            return None
        return dict(
            text_sha256=hashlib.sha256(state["text"].encode()).hexdigest(),
            **_prose_match(page, state["text"], state["spots"]),
            nonempty=bool(state["text"]),
            visible=visible,
            served_assets=served_assets,
            tools=tools["registered"],
            missing=bool(missing),
            active_missing=bool(missing - paired._IGNORED),
            errors=bool(await tab.page_errors()),
        )


async def compare(browser, observer, page, assets):
    """Return counts, never URLs, readable text, tool names, or content fingerprints."""
    from playwright.async_api import Error

    if not observer.compare_text or not paired._verified(page, page.requested_url):
        raise ValueError("expected text comparison and verified page")
    if any(
        url == page.requested_url or not paired._verified(asset, url)
        for url, asset in assets.items()
    ):
        raise ValueError("unverified reference asset")

    async def fetch(url, *, asset_origin=None):
        return page if url == page.requested_url else assets.get(url)

    actual = await observer.observe(page, fetch, max_assets=12, expanded_assets=True)
    try:
        reference = await _reference(browser, page, assets, observer.settle_ms)
    except (Error, TimeoutError, UnicodeError):
        reference = None
    result = Counter(attempted=1)
    if not reference or actual.get("error") or not actual.get("text_sha256"):
        result["unmatched"] += 1
        return result

    result["matched"] += 1
    if reference.get("prose"):
        result["prose_" + reference["prose"]] += 1
        result["on_screen"] += reference["on_screen"]
        result["hit"] += reference["hit"]
    result["missing_files"] += reference["missing"]
    result["active_missing"] += reference["active_missing"]
    result["complete"] += (
        actual["complete"] and not reference["missing"] and not reference["errors"]
    )
    if actual["visible_text_chars"] or reference["nonempty"]:
        result["text_comparable"] += 1
        result["text_equal"] += actual["text_sha256"] == reference["text_sha256"]
    result["gates_seen"] += any(actual["visible"].values()) or any(reference["visible"].values())
    same_gates = actual["visible"] == reference["visible"]
    result["gate_equal"] += same_gates
    result["positive_gate_equal"] += same_gates and any(reference["visible"].values())
    tools = actual["webmcp"]["registered"]
    if tools is None or reference["tools"] is None:
        result["tools_unsupported"] += 1
    else:
        result["tools_comparable"] += 1
        result["tools_equal"] += reference["tools"] == tools
    result["guarded_with_tools"] += bool(tools)
    if assets and tools is not None:
        # Compare the original 12-slot policy with the exact pinned files on disk,
        # then withhold those adapters. This cannot establish a site's live inventory.
        declared = paired.declared_assets(page, expanded_assets=True)
        pinned = {url for url, (_, pin) in declared.items() if pin and url in assets}
        if pinned:
            with_adapter, without = [
                await observer.observe(
                    page, fetch, max_assets=12, expanded_assets=True, cached_urls=urls
                )
                for urls in (frozenset(assets), frozenset(assets) - pinned)
            ]
            if all(
                not arm.get("error") and arm["webmcp"]["supported"]
                for arm in (with_adapter, without)
            ):
                result["adapter_matched"] += 1
                result["adapter_original"] += bool(tools)
                result["adapter_budget"] += "asset_budget" in actual["incomplete_reasons"]
                result["adapter_cached"] += bool(with_adapter["webmcp"]["registered"])
                result["adapter_withheld"] += bool(without["webmcp"]["registered"])
                result["adapter_complete"] += with_adapter["complete"]
    return result


async def cases():
    """All selected work pages plus landings with verified cached assets in wave one."""
    follow = pilot_assets.follow
    targets, cohort = follow.crux.plan()
    jobs = await pilot_assets.plan()
    saved = follow.runner.load_results({h: {"stage": "assets"} for h in cohort}, pilot_assets.CACHE)
    cached = {host: (job, files) for host, job, files, _ in pilot_assets.cached_pages(jobs, saved)}
    works = follow.load_results()
    with (pilot_sources.OUT / "matrix.jsonl").open() as stream:
        for target, row in zip(targets, map(json.loads, stream), strict=True):
            host = row["sample"]
            if target["host"] != host:
                raise ValueError("unexpected reference sample order")
            if host in cached:
                job, files = cached[host]
                receipt = pilot_sources.primary(target)["requests"][-1]
                page = await pilot_sources.saved_page(receipt)
                if not page or job["key"] != paired.chrome.replay_key(
                    page.requested_url, page.text
                ):
                    raise ValueError("asset cache does not belong to this landing page")
                yield "landing", page, files
            work = row.get("work", {})
            if work.get("page_outcome") == "html":
                receipt = works[host]["work"]
                page = await pilot_sources.saved_page(receipt)
                if (
                    not page
                    or receipt["at"] != work["at"]
                    or receipt["sha256"] != work["html_sha256"]
                ):
                    raise ValueError("work page differs from the frozen sample")
                yield "work", page, {}


async def cached_responses(page, files):
    """Build in-memory responses; the early cache kept file bytes, not all headers."""

    def reply(request):
        url = str(request.url)
        kind = paired.chrome.asset_type(page.requested_url, url)
        mime = {"script": "text/javascript", "stylesheet": "text/css"}[kind]
        return httpx.Response(200, headers={"content-type": mime}, text=files[url])

    if not files:
        return {}
    async with SiteClient(
        ScanConfig(request_delay_seconds=0), transport=httpx.MockTransport(reply)
    ) as client:
        return {url: await client.get(url) for url in files}


async def verified_cases():
    cohort = hashlib.sha256()
    async for kind, page, files in cases():
        identity = [kind, page.requested_url, page.evidence.content_sha256, sorted(files.items())]
        cohort.update(json.dumps(identity).encode())
        yield kind, page, await cached_responses(page, files)
    if cohort.hexdigest() != COHORT:
        raise ValueError("unexpected saved reference cohort")


async def run():
    totals = dict(landing=Counter(), work=Counter())
    async with (
        stock_browser() as browser,
        paired.PairedBrowser(compare_text=True, timeout=12) as observer,
    ):
        async for kind, page, assets in verified_cases():
            totals[kind].update(await compare(browser, observer, page, assets))
        return dict(
            version=1,
            channel="chrome",
            chrome=browser.version,
            chromium=observer.browser.version,
            cohort_sha256=COHORT,
            **totals,
        )


async def compare_budget(observer, page, assets):
    """Two six-slot replays. A cache miss uses a slot in both, but never contacts a site."""

    async def fetch(url, *, asset_origin=None):
        return page if page.requested_url == url else assets.get(url)

    arms = {
        name: await observer.observe(page, fetch, max_assets=6, reserve_adapter=reserve)
        for name, reserve in (("original", False), ("reserved", True))
    }
    result = Counter(attempted=1)
    if any(row.get("error") for row in arms.values()):
        return result
    result["matched"] += 1
    if not all(row["webmcp"]["supported"] for row in arms.values()):
        return result
    result["both_supported"] += 1
    for name, row in arms.items():
        result[name] += bool(row["webmcp"]["registered"])
        result[name + "_slots"] += row["asset_requests"]
        result[name + "_complete"] += row["complete"]
        result[name + "_cached"] += row["served_assets"]
    result["newly_registered"] += result["reserved"] and not result["original"]
    return result


async def run_budget():
    counts = Counter()
    async with paired.PairedBrowser(timeout=12) as observer:
        async for kind, page, assets in verified_cases():
            if kind == "landing" and any(map(paired.chrome.webmcp_script, assets)):
                counts.update(await compare_budget(observer, page, assets))
        return dict(
            version=1, cohort_sha256=COHORT, chromium=observer.browser.version, counts=counts
        )


def validate_budget(data):
    c = Counter(data["counts"])
    if (
        data["version"] != 1
        or data["cohort_sha256"] != COHORT
        or c["attempted"] != 17
        or not 0 <= c["both_supported"] <= c["matched"] <= c["attempted"]
        or not 0 <= c["newly_registered"] <= c["reserved"] <= c["both_supported"]
        or not 0 <= c["original"] <= c["both_supported"]
        or any(
            not 0 <= c[arm + "_cached"] <= c[arm + "_slots"] <= 6 * c["both_supported"]
            for arm in ("original", "reserved")
        )
    ):
        raise ValueError("inconsistent adapter comparison")
    return data


def validate(data):
    if data["version"] != 1 or data["channel"] != "chrome" or data["cohort_sha256"] != COHORT:
        raise ValueError("unexpected saved reference cohort")
    for name, n in (("landing", 20), ("work", 105)):
        c = Counter(data[name])
        if (
            c["attempted"] != n
            or c["matched"] + c["unmatched"] != n
            or c["tools_comparable"] + c["tools_unsupported"] != c["matched"]
            or c["text_equal"] > c["text_comparable"]
            or c["tools_equal"] > c["tools_comparable"]
            or c["matched"] - c["gate_equal"] > c["gates_seen"]
            or c["active_missing"] > c["missing_files"]
            or c["prose_all"] + c["prose_some"] + c["prose_none"] > c["matched"]
            or not c["hit"] <= c["on_screen"] <= c["prose_all"] + c["prose_some"] + c["prose_none"]
            or any(v > c["adapter_matched"] for k, v in c.items() if k.startswith("adapter_"))
            or c["missing_files"] + c["complete"] > c["matched"]
            or any(
                type(v) is not int
                or not 0 <= v <= (n if key in {"attempted", "unmatched"} else c["matched"])
                for key, v in c.items()
            )
        ):
            raise ValueError("inconsistent browser reference totals")
    return data


def load():
    if not OUT.is_file():
        return None
    data = validate(json.loads(OUT.read_bytes()))
    if BUDGET.is_file():
        budget = validate_budget(json.loads(BUDGET.read_bytes()))
        if budget["chromium"] == data.get("chromium"):
            data["adapter_budget"] = budget["counts"]
    return data


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--adapter-budget", action="store_true", help="compare six-slot policies")
    if parser.parse_args().adapter_budget:
        path, data = BUDGET, validate_budget(asyncio.run(run_budget()))
    else:
        path, data = OUT, validate(asyncio.run(run()))
    payload = json.dumps(data, sort_keys=True, indent=2)
    write(path, payload + "\n")
    print(payload)
