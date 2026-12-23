"""Recheck partial cues in stock Chrome on the original HTML. No network or saved text."""

import argparse
import asyncio
import json

from web_openness.article_text import MAX_DOCUMENT_CHARS, _fingerprint
from web_openness.playwright_worker import _DOCUMENT_COUNTS_SCRIPT, MARKER_SELECTORS

if __package__:
    from . import pilot_browser_benchmark as benchmark
    from . import pilot_browser_evidence as evidence
else:
    import pilot_browser_benchmark as benchmark
    import pilot_browser_evidence as evidence

ref, sources = benchmark.ref, benchmark.sources
OUT = sources.OUT / "cue-checks.json"
LARGE = sources.OUT / "cue-large.json"
REPLAY_CHARS = 2_000_000

# Deliberately use the browser's HTML parser rather than the collector's Python
# extractor. Both views can still miss the same script; agreement is not completeness.
_COMPARE = r"""
async function(html, selectors) {
    function read(root) {
        const ignored = "nav,aside,footer,script,style,template,noscript";
        const all = selector => Array.from(root.querySelectorAll(selector))
            .filter(el => !el.closest(ignored));
        const articles = all("article");
        if (articles.some(a => a.parentElement?.closest("article"))) return null;
        const region = articles.length ? "article" : "main";
        const candidates = articles.length > 1
            ? articles.filter(a => a.querySelector("h1")) : all(region);
        if (candidates.length !== 1) return null;
        const target = candidates[0];
        const descendants = Array.from(target.querySelectorAll("*"));
        if (target.shadowRoot || descendants.some(e => e.shadowRoot)) return null;
        const normalized = s => s.trim().replace(/\s+/g," ");
        const lines = [];
        let laidOut = true;
        for (const p of target.querySelectorAll("p")) {
            if (p.closest(ignored + ",header")) continue;
            const copy = p.cloneNode(true);
            copy.querySelectorAll(ignored).forEach(el => el.remove());
            copy.querySelectorAll("br").forEach(el => el.replaceWith(" "));
            const line = normalized(copy.textContent);
            if (!line) continue;
            lines.push(line);
            if (root === document && (!shown(p) || normalized(p.innerText) !== line)) {
                laidOut = false;
            }
        }
        return lines.length ? {region, lines, laidOut} : null;
    }
    function shown(el) {
        if (el.closest("[hidden],[inert],[aria-hidden=true i]")) return false;
        if (!el.checkVisibility({opacityProperty:true, visibilityProperty:true})) return false;
        const box = el.getBoundingClientRect();
        return box.width > 0 && box.height > 0;
    }
    function snapshot() {
        const visible = {};
        for (const [key, css] of Object.entries(selectors)) {
            visible[key] = Array.from(document.querySelectorAll(css.join(","))).some(el => {
                if (!shown(el)) return false;
                if (key !== "login") return true;
                // A newsletter "signin" action or a hidden state form isn't a login prompt.
                const fields = el.querySelectorAll(
                    'input[type=password], input[autocomplete~="username" i]'
                );
                return Array.from(fields).some(field => !field.disabled && shown(field));
            });
        }
        return {visible, text:document.body?.innerText.trim() ?? "",
                content:read(document), url:location.href};
    }
    const original = read(new DOMParser().parseFromString(html, "text/html"));
    const first = snapshot();
    await new Promise(resolve => setTimeout(resolve, 200));
    const last = snapshot();
    if (JSON.stringify(first) !== JSON.stringify(last)) return null;
    const result = {settled:true, controls_checked:true,
                    visible:last.visible, visible_text_chars:last.text.length};
    if (original && original.region === last.content?.region) {
        result.region = original.region;
        result.paragraphs_laid_out = last.content.laidOut;
        result.prose = JSON.stringify(original.lines) === JSON.stringify(last.content.lines)
            ? "unchanged" : "changed";
    }
    return result;
}
"""


async def inspect(session, world, html):
    result = await session.send(
        "Runtime.callFunctionOn",
        {
            "executionContextId": world,
            "functionDeclaration": _COMPARE,
            "arguments": [{"value": html}, {"value": MARKER_SELECTORS}],
            "awaitPromise": True,
            "returnByValue": True,
        },
    )
    if "exceptionDetails" in result:
        raise ValueError("could not inspect the reference page")
    return result["result"]["value"]


def candidates(rows, targets):
    selected = []
    for row, target in zip(rows, targets, strict=True):
        visit = row["project"]
        if (
            row["sample"] != target["host"]
            or visit["sample"] != row["sample"]
            or row["domain"] != target["domain"]
            or visit["domain"] != row["domain"]
        ):
            raise ValueError("wrong panel order")
        browser = visit.get("browser") or {}
        if (
            "followup" not in row
            and visit["page_outcome"] == "html"
            and browser.get("mode") == "offline_replay"
            and browser.get("cached_assets") == 0
            and any(
                visit["cells"][k]["status"] == "partial" for k in (evidence.PROSE, evidence.GATES)
            )
        ):
            selected.append((target, visit))
    return selected


async def replay(selected):
    from playwright.async_api import Error

    prior = sources.prior_visits([t for t, _ in selected])
    matches = {}
    async with ref.stock_browser() as browser:
        for target, visit in selected:
            page = await benchmark.captured(target, visit, prior=prior)
            if not page or not ref.paired._verified(page, page.requested_url):
                continue
            try:
                state = await ref._reference(browser, page, {}, 250, inspect=inspect)
            except (TimeoutError, Error):
                continue
            if state:
                matches[target["host"]] = {
                    **state,
                    **{k: visit[k] for k in ("at", "host", "html_sha256")},
                }
    return {
        "snapshot": benchmark.fingerprint(selected),
        "views": matches,
        "chrome": browser.version,
    }


def load(selected):
    if not OUT.is_file():
        return {}
    data = json.loads(OUT.read_bytes())
    if data["snapshot"] != benchmark.fingerprint(selected):
        return {}  # An older panel cannot corroborate new visits.
    if data["views"].keys() - {t["host"] for t, _ in selected}:
        raise ValueError("unknown corroboration target")
    return data["views"]


def _large_candidate(row):
    v = row["project"]
    view = v.get("browser") or {}
    return (
        "followup" not in row
        and v.get("source") == "crux-wave-1"
        and v["page_outcome"] == "html"
        and view.get("mode") == "offline_replay"
        and view.get("cached_assets") == 0
        and v["cells"][evidence.PROSE].get("status") == "unknown"
        and v["cells"][evidence.PROSE].get("reason") == "no_comparable_paragraphs"
    )


async def _expanded(session, world, html):
    """Keep the live limit unchanged. Compare two bounded Chromium snapshots in memory."""
    script = f"""(async () => {{
        const read = () => ({_DOCUMENT_COUNTS_SCRIPT})({REPLAY_CHARS});
        const a = read();
        await new Promise(resolve => setTimeout(resolve, 200));
        const b = read();
        return JSON.stringify(a) === JSON.stringify(b) ? b : null;
    }})()"""
    result = await session.send(
        "Runtime.evaluate",
        {
            "contextId": world,
            "expression": script,
            "awaitPromise": True,
            "returnByValue": True,
        },
    )
    state = result["result"].get("value")
    if not state or not state["visibleTextChars"]:
        return None
    for region in ("article", "main"):
        rendered = _fingerprint(state[region + "Html"] or "", region, max_chars=REPLAY_CHARS)
        if rendered and (source := _fingerprint(html, region, max_chars=REPLAY_CHARS)):
            return dict(
                region=region,
                prose="unchanged" if source == rendered else "changed",
                visible_text_chars=state["visibleTextChars"],
            )
    return None


async def replay_large(rows, targets):
    from playwright.async_api import Error

    views = {}
    async with ref.stock_browser() as chrome, ref.paired.chrome.SavedBrowser() as chromium:
        for row, target in zip(rows, targets, strict=True):
            if not _large_candidate(row):
                continue
            visit = row["project"]
            if row["sample"] != target["host"] or visit["sample"] != target["host"]:
                raise ValueError("wrong large-page replay target")
            page = await benchmark.captured(target, visit)
            if not page or not MAX_DOCUMENT_CHARS < len(page.text) <= REPLAY_CHARS:
                continue
            if not ref.paired._verified(page, page.requested_url):
                raise ValueError("invalid archived response")
            if not any(
                _fingerprint(page.text, k, max_chars=REPLAY_CHARS) for k in ("article", "main")
            ):
                continue
            item = {k: visit[k] for k in ("host", "at", "html_sha256")}
            views[row["sample"]] = item
            try:
                actual, other = await asyncio.gather(
                    ref._reference(chromium.browser, page, {}, 250, inspect=_expanded),
                    ref._reference(chrome, page, {}, 250, inspect=inspect),
                )
            except (Error, TimeoutError):
                continue
            if actual and other and other.get("prose"):
                item.update(actual=actual, other=other)
        return dict(views=views, chromium=chromium.browser.version, chrome=chrome.version)


def with_large_pages(rows, references):
    """Attach only a matching pair of prose comparisons, not its other page clues."""
    if not LARGE.is_file():
        return references, None
    views = json.loads(LARGE.read_bytes())["views"]
    references = dict(references)
    stats = dict(eligible=0, paired=0, corroborated=0)
    for row in rows:
        host, visit = row["sample"], row["project"]
        if host not in views or not _large_candidate(row):
            continue
        item = views[host]
        if any(not visit.get(k) or item[k] != visit[k] for k in ("host", "at", "html_sha256")):
            continue
        stats["eligible"] += 1
        if "actual" not in item:
            continue
        actual, other = item["actual"], item["other"]
        stats["paired"] += 1
        if (
            actual["script_errors"]
            or not actual["visible_text_chars"]
            or not evidence.paragraphs(actual)
        ):
            continue
        keys = (
            "region",
            "prose",
            "visible_text_chars",
            "paragraphs_laid_out",
            "active_missing",
            "script_errors",
            "settled",
        )
        reference = references.get(host, {k: visit[k] for k in ("host", "at", "html_sha256")})
        reference = reference | {k: other[k] for k in keys} | {"paired_prose": actual}
        if evidence.assess(row, reference)[evidence.PROSE] == "corroborated":
            references[host] = reference
            stats["corroborated"] += 1
    return references, stats


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument(
        "--large", action="store_true", help="check bounded larger captures in two browsers"
    )
    targets, _ = sources.crux_pilot.plan()
    with (sources.OUT / "panel-v2.jsonl").open() as stream:
        rows = list(map(json.loads, stream))
    if cli.parse_args().large:
        result = asyncio.run(replay_large(rows, targets))
        ref.write(LARGE, json.dumps(result, sort_keys=True) + "\n")
        print(with_large_pages(rows, {})[1])
        raise SystemExit
    selected = candidates(rows, targets)
    result = asyncio.run(replay(selected))
    ref.write(OUT, json.dumps(result, sort_keys=True) + "\n")
    print(f"{len(result['views'])}/{len(selected)} stable stock Chrome views")
