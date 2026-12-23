"""Recheck saved paragraphs in Chrome and Chromium. Linked pages never fill landing gaps."""

import asyncio
import json
from collections import Counter
from dataclasses import replace
from urllib.parse import urlsplit

if __package__:
    from . import pilot_browser_evidence as evidence
    from . import pilot_corroboration as cues
else:
    import pilot_browser_evidence as evidence
    import pilot_corroboration as cues

ref, sources = cues.ref, cues.sources
OUT = sources.OUT / "cue-prose-bound.json"
IDENTITY = ("host", "at", "html_sha256", "source")

# Measure one visible text fragment, not the midpoint of a potentially empty container.
# Never scroll or interact. A hit is not evidence that the whole article was accessible.
_SCREEN = """
() => {
    const text = document.body?.innerText.trim() ?? '';
    const omit = 'nav,aside,footer,header,script,style,template,noscript,' +
        '[hidden],[inert],[aria-hidden=true i]';
    const roots = tag => [...document.querySelectorAll(tag)].filter(el => !el.closest(omit));
    const articles = roots('article');
    const selected = articles.length > 1 ? articles.filter(a => a.querySelector('h1')) :
        articles.length ? articles : roots('main');
    if (selected.length !== 1) return {text, frontmost:false};
    for (const p of selected[0].querySelectorAll('p')) {
        if (p.closest(omit)) continue;
        const nodes = document.createTreeWalker(p, NodeFilter.SHOW_TEXT);
        while (nodes.nextNode()) {
            const t = nodes.currentNode, el = t.parentElement;
            if (!t.data.trim() || el.closest(omit) ||
                !el.checkVisibility({opacityProperty:true, visibilityProperty:true})) continue;
            const range = document.createRange();
            range.selectNodeContents(t);
            for (const r of range.getClientRects()) {
                const x = r.left + r.width/2, y = r.top + r.height/2;
                if (r.width > 0 && r.height > 0 && x >= 0 && x < innerWidth && y >= 0 &&
                    y < innerHeight && document.elementFromPoint(x,y) === el)
                    return {text, frontmost:true};
            }
        }
    }
    return {text, frontmost:false};
}
"""


def _inspect(parser):
    async def inspect(session, world, html):
        async def screen():
            result = await session.send(
                "Runtime.callFunctionOn",
                dict(executionContextId=world, functionDeclaration=_SCREEN, returnByValue=True),
            )
            return result["result"].get("value")

        before = await screen()
        state = await parser(session, world, html)
        if not state or not before or not before["text"] or before != await screen():
            return None
        return dict(state, **before)

    return inspect


def _matched(check):
    """The two parsers must compare the same landmark and report the same change."""
    if not check:
        return False
    first, other = check["paired_prose"], check
    a, b = evidence.paragraphs(first), evidence.paragraphs(other)
    if not a or not b or not all(a[k] == b[k] for k in ("region", "prose")):
        return False
    return (
        check["same_text"] is True
        and type(check["active_missing"]) is bool
        and type(check["frontmost"]) is bool
        and all(
            type(v[k]) is int and v[k] >= 0
            for v in (first, other)
            for k in ("script_errors", "visible_text_chars", "served_assets")
        )
        and min(first["visible_text_chars"], other["visible_text_chars"]) > 0
        and first["script_errors"] == other["script_errors"] == 0
        and first["served_assets"] == other["served_assets"]
        and other["settled"] is True
        and other["paragraphs_laid_out"] is True
    )


async def compare(chromium, chrome, page, assets):
    """Only persist counts and labels. Text is transient, including across the two views."""
    from playwright.async_api import Error

    if not ref.paired._verified(page, page.requested_url) or any(
        url == page.requested_url or not ref.paired._verified(item, url)
        for url, item in assets.items()
    ):
        raise ValueError("invalid archived response")
    try:
        first, other = await asyncio.gather(
            ref._reference(chromium, page, assets, 350, inspect=_inspect(cues._expanded)),
            ref._reference(chrome, page, assets, 350, inspect=_inspect(cues.inspect)),
        )
    except (Error, TimeoutError):
        return None
    if not first or not other:
        return None

    def summary(view):
        return {
            k: view.get(k)
            for k in ("region", "prose", "visible_text_chars", "script_errors", "served_assets")
        }

    return dict(
        **summary(other),
        paired_prose=summary(first),
        settled=other["settled"],
        paragraphs_laid_out=other.get("paragraphs_laid_out"),
        same_text=first["text"] == other["text"],
        frontmost=first["frontmost"] and other["frontmost"],
        active_missing=first["active_missing"] or other["active_missing"],
    )


def _eligible(page):
    return page and any(
        cues._fingerprint(page.text, region, max_chars=cues.REPLAY_CHARS)
        for region in ("article", "main")
    )


async def _work_check(chromium, chrome, page, assets):
    result = await compare(chromium, chrome, page, assets)
    if _matched(result) and result["prose"] == "changed":
        # Add a second, stricter policy. Retain the original policy and response bytes.
        headers = page.headers.copy()
        key = "content-security-policy"
        headers[key] = ", ".join(filter(None, (headers.get(key), "script-src 'none'")))
        result["control"] = await compare(chromium, chrome, replace(page, headers=headers), assets)
    return result


def _counts(checks):
    result = Counter(
        eligible=0, paired=0, corroborated=0, changed=0, unchanged=0, frontmost=0, missing_files=0
    )
    for check in checks:
        result["eligible"] += 1
        result["paired"] += check is not None
        if _matched(check):
            result["corroborated"] += 1
            result[check["prose"]] += 1
            result["frontmost"] += check["frontmost"]
            result["missing_files"] += check["active_missing"]
    return result


def _work_id(page, by_host):
    host = urlsplit(page.requested_url).netloc
    if host not in by_host:
        raise ValueError("unknown linked host")
    row = by_host[host]
    work = row["project"]["work"]
    if (
        row["project"]["host"] != host
        or work["source"] != "followup"
        or work["host"] != host
        or work["page_outcome"] != "html"
        or page.evidence.started_at.isoformat() != work["at"]
        or page.evidence.content_sha256 != work["html_sha256"]
    ):
        raise ValueError("different linked page")
    return {k: work[k] for k in IDENTITY}


async def replay(rows, targets):
    prior = sources.prior_visits(targets)
    previous = set(cues.load(cues.candidates(rows, targets)))
    if cues.LARGE.is_file():
        previous.update(json.loads(cues.LARGE.read_bytes())["views"])
    cache, landings, works = {}, {}, {}
    by_host = {r["sample"]: r for r in rows}
    total = 0
    async with ref.stock_browser() as chrome, ref.paired.chrome.SavedBrowser() as engine:
        async for kind, page, assets in ref.verified_cases():
            if kind == "landing":
                cache[page.requested_url, page.evidence.content_sha256] = assets
                continue
            total += 1
            identity = _work_id(page, by_host)
            if _eligible(page):
                host = identity["host"]
                if host in works:
                    raise ValueError("duplicate linked page")
                works[host] = dict(
                    visit=identity, check=await _work_check(engine.browser, chrome, page, assets)
                )

        for row, target in zip(rows, targets, strict=True):
            host = row["sample"]
            visit = row.get("followup", {}).get("measurement", row["project"])
            if (
                host != target["host"]
                or visit["sample"] != host
                or visit["domain"] != target["domain"]
            ):
                raise ValueError("wrong replay target")
            if host in previous or visit["page_outcome"] != "html":
                continue
            page = await cues.benchmark.captured(target, visit, prior=prior)
            if not _eligible(page):
                continue
            assets = cache.get((page.requested_url, visit["html_sha256"]), {})
            if len(assets) != (visit.get("browser") or {}).get("cached_assets", 0):
                raise ValueError("different saved files")
            landings[host] = dict(
                visit={k: visit[k] for k in IDENTITY},
                check=await compare(engine.browser, chrome, page, assets),
            )
        return dict(
            cohort=ref.COHORT,
            chrome=chrome.version,
            chromium=engine.browser.version,
            landings=landings,
            works=works,
            total=total,
        )


def _load():
    if not OUT.is_file():
        return None
    data = json.loads(OUT.read_bytes())
    if data["cohort"] != ref.COHORT or data["total"] != 105 or len(data["works"]) > 105:
        raise ValueError("unexpected cached page set")
    return data


def linked_samples(rows):
    """Matched, non-superseded work visits. For deduplication only; not new landing evidence."""
    data = _load()
    if not data:
        return set()
    confirmed = set()
    for row in rows:
        host, visit = row["sample"], row["project"]
        item = data["works"].get(host)
        if not item or row.get("followup") or not _matched(item["check"]):
            continue
        work = visit.get("work", {})
        if (
            visit.get("page_outcome") == "html"
            and visit["host"] == work.get("host") == host
            and work.get("page_outcome") == "html"
            and all(work.get(k) and work[k] == item["visit"][k] for k in IDENTITY)
        ):
            confirmed.add(host)
    return confirmed


def with_prose(rows, references):
    data = _load()
    if not data:
        return references, None
    updated = dict(references)
    checks = []
    for row in rows:
        host = row["sample"]
        if host not in data["landings"]:
            continue
        item = data["landings"][host]
        visit = row.get("followup", {}).get("measurement", row["project"])
        if visit["page_outcome"] != "html" or any(
            not visit.get(k) or visit[k] != item["visit"][k] for k in IDENTITY
        ):
            continue
        existing = updated.get(host)
        if evidence.assess(row, existing)[evidence.PROSE] in ("complete", "corroborated"):
            continue
        check = item["check"]
        checks.append(check)
        if not _matched(check):
            continue
        reference = item["visit"] | (existing or {}) | check
        if evidence.assess(row, reference)[evidence.PROSE] != "corroborated":
            raise ValueError("invalid paired prose replay")
        updated[host] = reference
    linked = [w["check"] for w in data["works"].values()]
    controlled = sum(
        1
        for result in linked
        if _matched(result)
        and result["prose"] == "changed"
        and _matched(control := result.get("control"))
        and control["region"] == result["region"]
        and control["prose"] == "unchanged"
    )
    works = dict(_counts(linked), total=data["total"], unchanged_without_scripts=controlled)
    return updated, dict(landings=_counts(checks), works=works)


if __name__ == "__main__":
    with (sources.OUT / "panel-v2.jsonl").open() as stream:
        rows = list(map(json.loads, stream))
    targets, _ = sources.crux_pilot.plan()
    data = asyncio.run(replay(rows, targets))
    ref.write(OUT, json.dumps(data, sort_keys=True) + "\n")
    print(with_prose(rows, {})[1])
