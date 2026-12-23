"""Offline confirmation of positive tool registrations. Chrome's WebMCP flag is on."""

import asyncio
import json
import re
from collections import Counter
from urllib.parse import urlsplit

from web_openness.agent_capabilities import tool_capabilities

if __package__:
    from . import pilot_browser_evidence as evidence
    from . import pilot_corroboration as cues
    from . import pilot_prose_replay
else:
    import pilot_browser_evidence as evidence
    import pilot_corroboration as cues
    import pilot_prose_replay

ref = cues.ref
OUT = cues.sources.OUT / "cue-tools.json"

# The primary collector uses CDP's toolsAdded events. Ask the browser's native API
# independently in an isolated world. Never invoke a tool or return its schema.
_INVENTORY = """
(async () => {
    if (!document.modelContext?.getTools) return null;
    async function names() {
        const tools = await document.modelContext.getTools();
        return tools.filter(t => t.window === window && t.origin === location.origin)
            .map(t => t.name).sort();
    }
    const before = await names();
    await new Promise(resolve => setTimeout(resolve, 250));
    const after = await names();
    if (JSON.stringify(before) !== JSON.stringify(after)) return null;
    return after;
})()
"""


async def inventory(session, world, html):
    result = await session.send(
        "Runtime.evaluate",
        {"contextId": world, "expression": _INVENTORY, "awaitPromise": True, "returnByValue": True},
    )
    names = result["result"].get("value")
    if (
        not isinstance(names, list)
        or not all(isinstance(n, str) and n for n in names)
        or len(set(names)) != len(names)
    ):
        return None
    return dict(registered=len(names), capabilities=tool_capabilities(names))


def candidates(rows):
    return {
        r["sample"]: v
        for r in rows
        if "followup" not in r
        and (v := r["project"]).get("source") == "crux-wave-1"
        and (v.get("browser") or {}).get("mode") == "offline_replay"
        and evidence.assess(r)[evidence.RUNTIME] == "witnessed"
    }


def identity(visit):
    return {k: visit[k] for k in ("host", "at", "html_sha256")}


async def compare(browser, page, assets):
    from playwright.async_api import Error

    if not ref.paired._verified(page, page.requested_url):
        raise ValueError("invalid tool landing")
    digest = None
    if assets:
        (url,) = assets
        digest = ref.paired.declared_assets(page, expanded_assets=True).get(url, (None, None))[1]
        if (
            not digest
            or not ref.paired._verified(assets[url], url)
            or (digest != assets[url].evidence.content_sha256)
        ):
            raise ValueError("unverified tool adapter")
    try:
        observed = await ref._reference(browser, page, assets, 350, inspect=inventory)
        control = (
            await ref._reference(browser, page, {}, 350, inspect=inventory) if digest else None
        )
    except (Error, TimeoutError):
        return None
    if not observed or (digest and (not control or observed["served_assets"] != 1)):
        return None
    return dict(observed, adapter=digest, withheld=control and control["registered"])


async def replay(rows):
    selected = candidates(rows)
    cache = {}
    async for kind, page, assets in ref.verified_cases():
        if kind == "landing" and urlsplit(page.requested_url).hostname in selected:
            cache[page.requested_url, page.evidence.content_sha256] = assets
    views = {}
    async with ref.paired.chrome.SavedBrowser(channel="chrome", enable_webmcp=True) as chrome:
        for t in cues.sources.crux_pilot.plan()[0]:
            if (v := selected.get(t["host"])) is None:
                continue
            page = await cues.benchmark.captured(t, v)
            if not page:
                continue
            assets = cache.get((page.requested_url, v["html_sha256"]), {})
            if len(assets) != v["browser"]["cached_assets"]:
                raise ValueError("tool adapter and visit disagree")
            if state := await compare(chrome.browser, page, assets):
                views[t["host"]] = identity(v) | state
        return dict(chrome=chrome.browser.version, cohort=ref.COHORT, views=views)


def summary(rows, references):
    """A flag-enabled result applies to native registrations only, never stock page content."""
    references, large = cues.with_large_pages(rows, references)
    references, prose = pilot_prose_replay.with_prose(rows, references)
    original = evidence.summary(rows, references)
    checks = {k: v for k, v in (("large_pages", large), ("prose_check", prose)) if v}
    if not OUT.is_file():
        return original | checks
    data = json.loads(OUT.read_bytes())
    if data["cohort"] != ref.COHORT:
        raise ValueError("unrecognized tool cohort")
    selected = candidates(rows)
    combined = dict(references)
    counts = Counter(
        eligible=len(selected), stock_sites=original["sites"]["corroborated_or_complete"]
    )
    adapters = set()
    for host, view in data["views"].items():
        visit = selected.get(host)
        if not visit or not all(view[k] == v for k, v in identity(visit).items()):
            continue  # Never use a reference from a superseded visit.
        n = view["registered"]
        pin = view["adapter"]
        if (
            evidence.capabilities(view["capabilities"], n) is None
            or bool(pin) != bool(visit["browser"]["cached_assets"])
            or (
                pin is not None
                and (not isinstance(pin, str) or not re.fullmatch("[a-f0-9]{64}", pin))
            )
            or type(view["served_assets"]) is not int
            or view["served_assets"] != int(bool(pin))
            or (not pin and view["withheld"] is not None)
            or (pin and (type(view["withheld"]) is not int or view["withheld"] < 0))
        ):
            raise ValueError("invalid tool comparison")
        counts["stable"] += 1
        if pin:
            adapters.add(pin)
        if not n or (pin and view["withheld"] != 0):
            continue
        second = dict(
            supported=True, complete=False, registered=n, capabilities=view["capabilities"]
        )
        combined[host] = references.get(host, identity(visit) | {"settled": True}) | {
            "webmcp": second
        }
        counts["withheld_zero"] += bool(pin)
        counts["missing_files"] += bool(view["active_missing"])
    result = evidence.summary(rows, combined)
    # Other cohorts can already have an independent desktop view.
    for label, key in (("corroborated", evidence.RUNTIME), ("intents", evidence.INTENTS)):
        counts[label] = (
            result["by_check"][key]["corroborated"] - original["by_check"][key]["corroborated"]
        )
    counts["distinct_adapters"] = len(adapters)
    if prose:
        linked = pilot_prose_replay.linked_samples(rows)
        overlap = sum(
            bool(
                set(evidence.assess(row, combined.get(row["sample"])).values())
                & {"complete", "corroborated"}
            )
            for row in rows
            if row["sample"] in linked
        )
        prose["works"].update(current=len(linked), additional=len(linked) - overlap)
    result["tool_check"] = counts
    return result | checks


if __name__ == "__main__":
    targets, _ = cues.sources.crux_pilot.plan()
    with (cues.sources.OUT / "panel-v2.jsonl").open() as stream:
        rows = list(map(json.loads, stream))
    result = asyncio.run(replay(rows))
    ref.write(OUT, json.dumps(result, sort_keys=True) + "\n")
    stats = summary(rows, cues.load(cues.candidates(rows, targets)))
    print(stats["tool_check"], stats["sites"])
