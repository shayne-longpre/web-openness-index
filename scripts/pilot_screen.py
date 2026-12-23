"""Compare stable first-screen text in stock Chrome and the study browser.

Both use the exact saved response. No live fallback. Only the website's own HTML is
used here, so agreement cannot establish a complete render or the absence of a gate.
"""

import asyncio
import json
import os
from collections import Counter

from web_openness.agent_capabilities import agent_capabilities

if __package__:
    from . import pilot_browser_benchmark as bench
    from . import pilot_browser_evidence as evidence
    from . import pilot_indicators, pilot_progress
    from .pilot_notices import notice
else:
    import pilot_browser_benchmark as bench
    import pilot_browser_evidence as evidence
    import pilot_indicators
    import pilot_progress
    from pilot_notices import notice

ref = bench.ref
OUT = bench.sources.OUT / "browser-screens.json"
IDENTITY = ("host", "source", "at", "html_sha256")

# A text node, not a container bounding box: a sticky banner can cover a line of prose.
# Require the entire run in the viewport and test the midpoint of each text fragment.
_SCREEN = r"""
(async () => {
    function read() {
        const body = document.body;
        if (!body) return null;
        const text = body.innerText;
        const walker = document.createTreeWalker(body, NodeFilter.SHOW_TEXT);
        const range = new Range(), hits = [];
        const omit = 'script,style,template,noscript,textarea,select,' +
            '[hidden],[inert],[aria-hidden=true]';
        for (let i=0; i<4000 && hits.length<24 && walker.nextNode(); i++) {
            const node = walker.currentNode, el = node.parentElement;
            const run = node.data.trim().replace(/\s+/gu, ' ');
            if (!el || run.length>512 || (run.match(/[\p{L}\p{N}]/gu) || []).length<12 ||
                el.closest(omit) ||
                !el.checkVisibility({opacityProperty:true,visibilityProperty:true})) continue;
            const style = getComputedStyle(el);
            if (parseFloat(style.fontSize)<8 ||
                style.webkitTextFillColor==='rgba(0, 0, 0, 0)') continue;
            range.selectNodeContents(node);
            const rects = Array.from(range.getClientRects());
            if (rects.length && rects.every(r => r.width>0 && r.height>=8 &&
                r.left>=0 && r.right<=innerWidth && r.top>=0 && r.bottom<=innerHeight &&
                document.elementFromPoint(r.x+r.width/2,r.y+r.height/2)===el)) hits.push(run);
        }
        return {text, hits};
    }
    const first = read();
    await new Promise(resolve => setTimeout(resolve, 300));
    const last = read();
    return first && JSON.stringify(first)===JSON.stringify(last) ? last : null;
})()
"""


async def inspect(session, world, _html):
    result = await session.send(
        "Runtime.evaluate",
        {"expression": _SCREEN, "contextId": world, "returnByValue": True, "awaitPromise": True},
    )
    return result["result"].get("value")


def compare(first, second):
    """Each stage is a subset of the stage before it. Never save the strings or hashes."""
    if not first or not second:
        return "unstable"
    if not first["text"].strip() and not second["text"].strip():
        return "blank"
    if first["text"] != second["text"]:
        return "different"
    common = set(first["hits"]).intersection(second["hits"])
    text = " ".join(first["text"].split())
    return "frontmost" if any(run in text for run in common) else "text_only"


async def measure(observer, chrome, page, *, recover=False):
    from playwright.async_api import Error

    async def cached(url, *, asset_origin=None):
        return page if url == page.requested_url else None

    if not ref.paired._verified(page, page.requested_url) or notice(page, rules=False):
        return dict(result="excluded")
    actual = await observer.observe(page, cached, max_assets=0, inspect=inspect)
    first = actual.pop("inspection", None)
    if actual.get("error") or actual.get("sha256") != page.evidence.content_sha256:
        reason = actual.get("error") or "digest_mismatch"
        if reason not in {
            "navigation_blocked",
            "browser_event_limit",
            "digest_mismatch",
            "TimeoutError",
        }:
            reason = "browser_error"
        return dict(result="failed", reason=reason)
    try:
        other = await ref._reference(chrome, page, {}, observer.settle_ms, inspect=inspect)
    except (Error, TimeoutError, ValueError):
        other = None
    result = dict(result=compare(first, other))
    if other:
        result.update(
            missing=other["active_missing"] or bool(actual["blocked"].keys() - ref.paired._IGNORED),
            errors=bool(other["script_errors"] or actual["script_errors"]),
        )
    if recover and first and other:
        # This is a new observation of a previously unrendered capture, not a new visit.
        actual.update(mode="offline_replay", settled=True)
        # Screen agreement only establishes positive observations, never absence.
        actual["complete"] = actual["webmcp"]["complete"] = False
        result["view"] = actual
    return result


async def run(rows):
    targets, _ = bench.sources.crux_pilot.plan()
    prior = bench.sources.prior_visits(targets)
    records = {}
    selected = []
    for target, row in zip(targets, rows, strict=True):
        if target["host"] != row["sample"] or target["domain"] != row["domain"]:
            raise ValueError("wrong screen panel")
        m = row.get("followup", {}).get("measurement", row["project"])
        if pilot_progress.usable(row) and m["source"] in {
            "crux-wave-1",
            "recovery",
            "size_recheck",
            *bench.sources.PRIOR,
        }:
            selected.append((target, m))

    async def one(target, m):
        page = await bench.captured(target, m, prior=prior)
        if page is None:
            raise ValueError("missing screen capture")
        detail = await measure(
            observer, chrome, page, recover=not m.get("browser") or m.get("screen_replay", False)
        )
        records[target["host"]] = {k: m[k] for k in IDENTITY} | detail

    for start in range(0, len(selected), 40):
        async with (
            ref.stock_browser() as chrome,
            ref.paired.PairedBrowser(settle_ms=450, timeout=14) as observer,
        ):
            batch = selected[start : start + 40]
            for i in range(0, len(batch), 4):
                await asyncio.gather(*(one(t, m) for t, m in batch[i : i + 4]))
            print(len(records), Counter(r["result"] for r in records.values()), flush=True)
    return dict(records=records, chrome=chrome.version, chromium=observer.browser.version)


def attach(row, view, page):
    """Fill only a missing rendering from the same visit; never displace an existing one."""
    owner = row.get("followup", {})
    visit = owner.get("measurement", row["project"])
    digest = visit["html_sha256"]
    if (
        not digest
        or view.get("sha256") != digest
        or view.get("outcome") != "html"
        or view.get("mode") != "offline_replay"
        or not view.get("settled")
        or view.get("error")
        or visit.get("browser")
        or owner.get("pair")
        or page.evidence.content_sha256 != digest
        or view.get("served_assets") != 0
        or not visit.get("at")
        or view.get("at") != visit["at"]
        or view.get("complete") is not False
        or view.get("webmcp", {}).get("complete") is not False
    ):
        raise ValueError("invalid recovered browser observation")
    static = agent_capabilities(page.text, page.headers, source=page, max_chars=len(page.text))
    updates = {}
    pilot_indicators.add_browser(updates, static, view)
    cells = dict(visit["cells"])
    for key in evidence.KEYS:
        if cells[key]["status"] not in pilot_indicators.MEASURED:
            cells[key] = updates[key]
    found = {key for key, cell in cells.items() if cell["status"] in pilot_indicators.MEASURED}
    fresh = dict(visit, screen_replay=True, browser=view, cells=cells, measured=len(found))
    row["ever_measured"] = sorted(found.union(row["ever_measured"]))
    if owner:
        row["followup"] = dict(owner, measurement=fresh)
    else:
        row["project"] = fresh


async def apply(rows, targets):
    if not OUT.is_file():
        return None
    records = json.loads(OUT.read_bytes())["records"]
    counts = Counter(
        attempted=0,
        recovered=0,
        frontmost=0,
        text_only=0,
        different=0,
        blank=0,
        unstable=0,
        failed=0,
        missing=0,
        errors=0,
    )
    for row in rows:
        host = row["sample"]
        item = records.get(host)
        if not item or not pilot_progress.usable(row):
            continue
        visit = row.get("followup", {}).get("measurement", row["project"])
        if any(not visit.get(k) or visit[k] != item[k] for k in IDENTITY):
            continue  # A newer observation supersedes the stored copy.
        status = item["result"]
        if status == "excluded":
            continue
        if status not in {"frontmost", "text_only", "different", "blank", "unstable", "failed"}:
            raise ValueError("unknown screen outcome")
        counts["attempted"] += 1
        counts[status] += 1
        if status in {"frontmost", "text_only", "different", "blank"}:
            if not all(type(item[k]) is bool for k in ("missing", "errors")):
                raise ValueError("invalid screen diagnostics")
            counts["missing"] += item["missing"]
            counts["errors"] += item["errors"]
        if view := item.get("view"):
            if status in {"failed", "unstable"}:
                raise ValueError("screen check cannot support this render")
            target = targets[host]
            prior = (
                bench.sources.prior_visits([target])
                if visit["source"] in bench.sources.PRIOR
                else None
            )
            page = await bench.captured(target, visit, prior=prior)
            if page is None:
                raise ValueError("no original browser input")
            attach(row, view, page)
            counts["recovered"] += 1
    return counts


if __name__ == "__main__":
    os.umask(0o077)
    with (bench.sources.OUT / "panel-v2.jsonl").open() as stream:
        data = asyncio.run(run(list(map(json.loads, stream))))
    ref.write(OUT, json.dumps(data, sort_keys=True) + "\n")
