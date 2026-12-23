"""Fixed CrUX draw. Plan offline; --replay compares captured HTML in two offline browsers."""

import argparse
import asyncio
import hashlib
import json
import os
from collections import Counter
from urllib.parse import urljoin, urlsplit

from web_openness.domains import registrable_domain
from web_openness.frame import selection_key
from web_openness.static_html import parse_static_html

if __package__:
    from . import pilot_assets, pilot_quality, pilot_recovery
    from . import pilot_reference as ref
else:
    import pilot_assets
    import pilot_quality
    import pilot_recovery
    import pilot_reference as ref

sources = ref.pilot_sources
OUT = sources.OUT / "reference-strata.json"
LANDINGS = sources.OUT / "reference-landings.json"
SEED = "reader-reference-v1"
BANDS = (1000, 10000, 100000)
PER_BAND = 20


def draw(targets):
    """Choose on the original rank and hostname alone, never on which visits succeeded."""
    selected = []
    for band in BANDS:
        members = [t for t in targets if t["stratum_upper"] == band]
        if len(members) < PER_BAND:
            raise ValueError("incomplete reference stratum")
        selected.extend(sorted(members, key=lambda t: selection_key(SEED, t["host"]))[:PER_BAND])
    return selected


def sample(panel=None):
    if panel is None:
        with (sources.OUT / "panel-v2.jsonl").open() as stream:
            panel = list(map(json.loads, stream))
    targets, _ = sources.crux_pilot.plan()
    chosen = draw(targets)
    wanted = {t["host"] for t in chosen}
    rows = {}
    for target, row in zip(targets, panel, strict=True):
        host = target["host"]
        if row["sample"] != host or row["domain"] != target["domain"]:
            raise ValueError("mismatched benchmark panel")
        if host in wanted:
            visit = row.get("followup", {}).get("measurement", row["project"])
            if visit["sample"] != host:
                raise ValueError("mismatched benchmark visit")
            rows[host] = visit
    return [(t, rows[t["host"]]) for t in chosen]


async def captured(target, visit, *, prior=None):
    """Never borrow a prior page for a newer visit that did not retain its body."""
    if visit["source"] == "crux-wave-1":
        raw = sources.primary(target)
    elif prior is not None and visit["source"] in sources.PRIOR:
        raw = prior.get(target["host"])
        if not raw or raw["host"] != visit["host"]:
            raw = sources.verified_aliases([target]).get(target["host"])
        if not raw or raw["source"] != visit["source"]:
            raise ValueError("wrong landing source")
    elif visit["source"] == "size_recheck":
        path = sources.OUT / "size-recheck" / (target["host"] + ".json.gz")
        raw = sources._visit(sources._read(path)["result"]["capture"], "size_recheck")
    elif visit["source"] == "recovery":
        path = pilot_recovery.OUT / (target["host"] + ".json.gz")
        raw = sources._visit(sources._read(path)["visits"][-1], "recovery")
    else:
        return None
    if not raw or raw["host"] != visit["host"]:
        raise ValueError("wrong landing origin")
    receipt = raw["requests"][-1]
    if (
        not receipt["sha256"]
        or receipt["at"] != visit["at"]
        or receipt["sha256"] != visit["html_sha256"]
    ):
        raise ValueError("stale benchmark capture")
    return await sources.saved_page(receipt)


def fingerprint(rows):
    # A DNS-only update or unrelated label change must not invalidate an HTML replay.
    keys = ("sample", "host", "source", "at", "html_sha256")
    identity = [
        [t["stratum_upper"], t["url"], pilot_quality.result(v), *(v.get(k) for k in keys)]
        for t, v in rows
    ]
    return hashlib.sha256(json.dumps(identity).encode()).hexdigest()


async def evaluate(rows, browser=None, observer=None):
    bands = {}
    for target, visit in rows:
        band = str(target["stratum_upper"])
        group = bands.setdefault(band, dict(outcomes=Counter(), comparison=Counter()))
        outcome = pilot_quality.result(visit)
        group["outcomes"][outcome] += 1
        if outcome != "html":
            continue
        page = await captured(target, visit)
        if not page:
            continue
        group["available"] = group.get("available", 0) + 1
        if browser is not None:
            group["comparison"].update(await ref.compare(browser, observer, page, {}))
    return dict(seed=SEED, snapshot=fingerprint(rows), bands=bands)


async def replay(rows):
    async with (
        ref.stock_browser() as browser,
        ref.paired.PairedBrowser(compare_text=True, timeout=12) as observer,
    ):
        result = await evaluate(rows, browser, observer)
        result.update(chrome=browser.version, chromium=observer.browser.version)
        return result


def landings():
    """Fixed original visits, never substituted for a missing newer observation."""
    targets, _ = sources.crux_pilot.plan()
    rows = []
    with (sources.OUT / "panel.jsonl").open() as stream:
        for t, row in zip(targets, map(json.loads, stream), strict=True):
            m = row["project"]
            if m["sample"] != t["host"] or m["domain"] != t["domain"]:
                raise ValueError("changed landing cohort")
            if pilot_quality.result(m) == "html":
                rows.append((t, m))
    return rows


def file_budget(page):
    """Count declared files, not network traffic. Never schedule requests here."""
    parser = pilot_assets._Declarations()
    if not parse_static_html(parser, page.text):
        return Counter(unreadable=1)
    try:
        origin = urlsplit(page.requested_url).hostname
        base = urljoin(page.requested_url, parser.base or "")
        urls = {urljoin(base, u).partition("#")[0] for _, u in parser.links if u}
        urls = {u for u in urls if urlsplit(u).scheme in {"https", "http"}}
        others = {urlsplit(u).hostname for u in urls} - {origin}
        if None in others:
            return Counter(unreadable=1)
        external = any(registrable_domain(h) != registrable_domain(origin) for h in others)
    except ValueError:
        return Counter(unreadable=1)
    allowed, _ = ref.paired._asset_plan(page, expanded_assets=True, policy="site")
    fits_policy = urls <= allowed.keys() and len(others) <= 1
    return Counter(
        parsed=1,
        external=int(external),
        within_policy=int(fits_policy),
        six=int(fits_policy and len(urls) + len(others) <= 6),
        twelve=int(fits_policy and len(urls) + len(others) <= 12),
        over_twelve=int(len(urls) > 12),
    )


async def budgets(rows):
    prior = sources.prior_visits([t for t, _ in rows])
    counts = Counter()
    for t, visit in rows:
        page = await captured(t, visit, prior=prior)
        counts.update(file_budget(page) if page else {"unavailable": 1})
    return counts


async def compare_landings(rows):
    """Exercise the observer on all retained landings. Neither browser can use the network."""
    prior = sources.prior_visits([t for t, _ in rows])
    counts = Counter()
    for start in range(0, len(rows), 36):
        async with (
            ref.stock_browser() as browser,
            ref.paired.PairedBrowser(compare_text=True, timeout=12) as observer,
        ):

            async def one(target, visit):
                page = await captured(target, visit, prior=prior)
                if not page:
                    return Counter(unavailable=1)
                return await ref.compare(browser, observer, page, {})

            batch = rows[start : start + 36]
            for i in range(0, len(batch), 3):
                for item in await asyncio.gather(*(one(t, m) for t, m in batch[i : i + 3])):
                    counts.update(item)
            print(start + len(batch), "checked;", counts["matched"], "paired", flush=True)
    return dict(snapshot=fingerprint(rows), counts=counts, sites=len(rows))


def load_landings():
    if not LANDINGS.is_file():
        return None
    rows = landings()
    data = json.loads(LANDINGS.read_bytes())
    c = Counter(data["counts"])
    if (
        data["snapshot"] != fingerprint(rows)
        or data["sites"] != len(rows)
        or any(type(v) is not int or v < 0 for v in c.values())
        or c["attempted"] + c["unavailable"] != len(rows)
        or c["matched"] + c["unmatched"] != c["attempted"]
        or not c["text_equal"] <= c["text_comparable"] <= c["matched"]
        or not c["positive_gate_equal"] <= c["gates_seen"] <= c["matched"]
        or c["complete"] + c["missing_files"] > c["matched"]
    ):
        raise ValueError("inconsistent landing benchmark")
    return data


def load(panel=None):
    if not OUT.is_file():
        return None
    data = json.loads(OUT.read_bytes())
    rows = sample() if panel is None else sample(panel)
    if data["seed"] != SEED or data["snapshot"] != fingerprint(rows):
        return None
    if set(data["bands"]) != set(map(str, BANDS)):
        raise ValueError("unexpected browser comparison bands")
    for band, group in data["bands"].items():
        outcomes, comparison = Counter(group["outcomes"]), Counter(group["comparison"])
        expected = Counter(
            pilot_quality.result(v) for t, v in rows if str(t["stratum_upper"]) == band
        )
        if (
            outcomes != expected
            or any(type(v) is not int or v < 0 for v in comparison.values())
            or not 0 <= comparison["matched"] <= comparison["attempted"] <= outcomes["html"]
            or comparison["attempted"] != group.get("available", 0)
            or comparison["matched"] + comparison["unmatched"] != comparison["attempted"]
            or comparison["missing_files"] + comparison["complete"] > comparison["matched"]
            or comparison["text_equal"] > comparison["text_comparable"]
            or comparison["text_comparable"] > comparison["matched"]
        ):
            raise ValueError("inconsistent browser comparison totals")
    return data


def markdown(panel=None):
    """Only cite results from the exact panel visits on which they were measured."""
    data = load(panel)
    if not data:
        return ""
    groups = data["bands"].values()
    outcomes = sum((Counter(g["outcomes"]) for g in groups), Counter())
    views = sum((Counter(g["comparison"]) for g in groups), Counter())
    return (
        f"**Offline comparison.** We drew {PER_BAND} sites in each of three popularity bands "
        f"before checking availability. Of {outcomes.total()} sites, {outcomes['html']} returned "
        f"usable HTML and {views['attempted']} had a matching saved page. "
        f"Both browsers produced views on {views['matched']}. "
        f"Nonblank text matches: {views['text_equal']}/{views['text_comparable']}. "
        f"Of the paired views, {views['complete']} passed "
        "the rendering checks in both. This is a replay, not a live reader test."
    )


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    modes = cli.add_mutually_exclusive_group()
    modes.add_argument("--budget", action="store_true", help="count declared files offline")
    modes.add_argument("--landings", action="store_true", help="offline first-wave comparison")
    modes.add_argument(
        "--replay", action="store_true", help="run stock Chrome and guarded Chromium"
    )
    args = cli.parse_args()
    os.umask(0o077)
    if args.budget:
        print(asyncio.run(budgets(landings())))
        raise SystemExit
    if args.landings:
        result = asyncio.run(compare_landings(landings()))
        ref.write(LANDINGS, json.dumps(result, indent=2, sort_keys=True) + "\n")
        print(load_landings())
        raise SystemExit
    rows = sample()
    result = asyncio.run(replay(rows) if args.replay else evaluate(rows))
    payload = json.dumps(result, indent=2, sort_keys=True)
    if args.replay:
        ref.write(OUT, payload + "\n")
    print(payload)
