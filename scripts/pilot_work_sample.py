"""Compare work selectors on the same saved landings. No requests, URLs or page text out."""

import argparse
import asyncio
import json
from collections import Counter, defaultdict

from web_openness.page_selection import select_pages
from web_openness.probes import RobotsProbe
from web_openness.probes.base import ProbeContext
from web_openness.probes.robots import policy_allows
from web_openness.reader_access import reader_access

if __package__:
    from . import pilot_browser
    from . import pilot_followup as follow
    from . import pilot_sources as sources
else:
    import pilot_browser
    import pilot_followup as follow
    import pilot_sources as sources


def _change(old, new):
    if old and new:
        return "retained" if old == new else "changed"
    return "added" if new else "dropped" if old else "neither"


# The browser parses links independently, without visiting them or running page scripts.
DOM_LINK = r"""({html, home, url}) => {
    const doc = new DOMParser().parseFromString(html, 'text/html');
    const base = new URL(doc.querySelector('base[href]')?.getAttribute('href') ?? '', home);
    for (const a of doc.querySelectorAll('a[href]')) {
        if (a.closest('nav,footer,form,button,aside,dialog,[hidden],[inert],[aria-hidden=true]') ||
            a.matches('[download],[onclick],[data-action],[data-method],[role=button]') ||
            /\b(nofollow|sponsored|ugc)\b/i.test(a.rel)) continue;
        try { if (new URL(a.getAttribute('href'), base).href !== url) continue; }
        catch { continue; }
        return true;
    }
    return false;
}"""


async def compare(visit, row, work, counts, *, tab=None):
    rules, document = visit["requests"]
    if visit["host"] != row["host"] or bool(work) != bool(row.get("work")):
        raise ValueError("unexpected work or host in the saved panel")
    page = await sources.saved_page(document)
    if not page or page.evidence.content_sha256 != row["html_sha256"]:
        raise ValueError("landing does not match the measured page")
    host = visit["host"]
    ctx = ProbeContext(host, "https://" + host, follow.CONFIG, sources.SavedVisit([rules]))
    await RobotsProbe().collect(ctx)
    if not policy_allows(ctx, page.requested_url):
        raise ValueError("unexpected landing policy")
    choices = []
    for version in (1, 2, 3):
        draw = select_pages(
            page.requested_url,
            page.text,
            seed="page-v1",
            version=version,
            robots_tags=page.robots_tags,
        )
        totals = counts[f"v{version}"]
        totals[draw.status] += 1
        if draw.urls:
            allowed = policy_allows(ctx, draw.urls[0])
            totals["allowed_by_saved_rules"] += allowed
            if version == 3:
                counts["v3_candidates"][draw.kinds[0]] += 1
                if allowed:
                    counts["v3_allowed"][draw.kinds[0]] += 1
        choices.append(draw)
    old, new, typed = choices
    group = _change(old.urls, new.urls)
    counts["draws"][group] += 1
    counts["v2_to_v3"][_change(new.urls, typed.urls)] += 1
    if typed.urls and not new.urls:
        counts["v3_additions"][typed.kinds[0]] += 1
        if tab:
            match = await tab.evaluate(
                DOM_LINK, dict(html=page.text, home=page.requested_url, url=typed.urls[0])
            )
            counts["v3_dom_links"]["matched" if match else "missing"] += 1
    if work:
        prior = row["work"]
        if old.urls != (work["url"],) or prior["at"] != work["at"]:
            raise ValueError("selected work differs from the prior observation")
        if prior.get("html_sha256") and prior["html_sha256"] != work["sha256"]:
            raise ValueError("work does not match the measured page")
        cell = prior["cells"].get("human.article_evidence", {})
        counts[f"prior_prose_{group}"][cell.get("value", {}).get("prose", "unknown")] += 1


async def benchmark(tab=None):
    targets, _ = follow.crux.plan()
    prior = sources.prior_visits(targets)
    results = follow.load_results()
    counts = defaultdict(Counter)
    with (sources.OUT / "matrix.jsonl").open() as stream:
        for target, row in zip(targets, map(json.loads, stream), strict=True):
            host = target["host"]
            if host != row["sample"]:
                raise ValueError("unexpected sample order")
            if row["page_outcome"] == "html":
                visit = sources.primary(target) or prior[host]
                await compare(visit, row, results.get(host, {}).get("work"), counts, tab=tab)
    return counts


async def check_links():
    async with (
        pilot_browser.SavedBrowser() as engine,
        await engine.browser.new_context(offline=True, service_workers="block") as context,
    ):
        return await benchmark(await context.new_page())


# Separate implementation using the browser's parser, with no page navigation,
# script execution, or reuse of the Python parser's choice of article region.
DOM_COUNTS = r"""html => {
    const doc = new DOMParser().parseFromString(html, 'text/html');
    const articles = doc.querySelectorAll('article');
    const single = articles.length === 1;
    // Independent of the Open Graph declaration used by the Python classifier.
    const product_context = !!doc.querySelector('[itemprop~=price],form[action$="/cart/add"]');
    doc.querySelectorAll(
        'aside,footer,nav,form,figure,script,style,template,noscript,[hidden],' +
        '#comments,.comments-area,.comment-list,.comment-thread,.comment-body,' +
        '[itemprop~=comment],[aria-hidden=true],[inert],button,textarea,dialog,iframe,' +
        'svg,[amp-access],[subscriptions-section]'
    ).forEach(x => x.remove());
    doc.querySelectorAll('[style]').forEach(x => {
        if (x.style.display === 'none' || x.style.visibility === 'hidden') x.remove();
    });
    const headings = doc.querySelectorAll('h1');
    // Independent reference: start at the remaining heading, without using any
    // Open Graph or JSON-LD metadata read by the collector.
    let article = single ? articles[0] :
        headings.length === 1 && headings[0].closest('article,main');
    // A headline may be in a navigation trail, or share the h1 role with a byline.
    // Independently require a unique outer region with its own paragraphs.
    if (!article && !single) {
        const regions = new Set(Array.from(doc.querySelectorAll('p'))
            .filter(p => p.textContent.trim() && !p.closest('header,ul,ol,dl'))
            .map(p => p.closest('article,main'))
            .filter(r => r && !r.parentElement.closest('article')));
        if (regions.size === 1) article = regions.values().next().value;
    }
    if (!article || !article.isConnected) return {single: 'unscoped', product_context};
    const omit = single ? 'header' : 'header,article,ul,ol,dl';
    article.querySelectorAll(omit).forEach(x => x.remove());
    article.querySelectorAll('br').forEach(x => x.replaceWith(' '));
    const lines = Array.from(article.querySelectorAll('p'),
        p => p.textContent.trim().split(/\s+/).join(' ')).filter(Boolean);
    const characters = [...lines.join('')].length;
    const substantial = lines.length >= 2 && characters >= 400;
    const prose = substantial ? 'substantial' : lines.length ? 'short' : 'none';
    return {single: single ? prose : 'unscoped', paragraphs: lines.length, characters,
        product_context};
}"""
DOM_PROSE = f"html => ({DOM_COUNTS})(html).single"


async def check_prose():
    """Compare bins on retained work pages, including the unscoped and unknown bins."""
    results = follow.load_results()
    counts = defaultdict(Counter)
    changes = Counter()
    withdrawn = Counter()
    async with pilot_browser.SavedBrowser() as engine:
        context = await engine.browser.new_context(offline=True, service_workers="block")
        with (sources.OUT / "matrix.jsonl").open() as stream:
            for row in map(json.loads, stream):
                work = row.get("work")
                if not work or work["page_outcome"] != "html":
                    continue
                receipt = results[row["sample"]]["work"]
                page = await sources.saved_page(receipt)
                if (
                    not page
                    or receipt["at"] != work["at"]
                    or page.evidence.content_sha256 != work["html_sha256"]
                ):
                    raise ValueError("work page does not match the saved measurement")
                tab = await context.new_page()
                try:
                    reference = await tab.evaluate(DOM_COUNTS, page.text)
                finally:
                    await tab.close()
                value = work["cells"]["human.article_evidence"].get("value") or {}
                old = value.get("prose", "unknown")
                counts[old][reference["single"]] += 1
                current = reader_access(
                    page.text, page.requested_url, max_chars=follow.CONFIG.max_response_bytes
                )
                if old != "unknown" and current.get("non_article") == "product":
                    withdrawn["product_pages"] += 1
                    withdrawn["price_or_cart_in_dom"] += reference["product_context"]
                elif current["prose"] != old:
                    matched = "paragraphs" in reference and all(
                        current[k] == reference[k] for k in ("paragraphs", "characters")
                    )
                    changes[old, current["prose"], matched] += 1
        await context.close()
    return {
        "saved_vs_single_article": counts,
        "withdrawn": withdrawn,
        "reclassified": [
            dict(before=a, after=b, exact_dom_counts=match, pages=n)
            for (a, b, match), n in changes.items()
        ],
    }


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    modes = cli.add_mutually_exclusive_group()
    modes.add_argument("--check-prose", dest="run", action="store_const", const=check_prose)
    modes.add_argument("--check-links", dest="run", action="store_const", const=check_links)
    cli.set_defaults(run=benchmark)
    print(json.dumps(asyncio.run(cli.parse_args().run()), indent=2, sort_keys=True))
