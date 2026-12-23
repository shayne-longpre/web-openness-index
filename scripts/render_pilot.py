"""Run Chromium on retained bytes only. Never use a live page as a fallback."""

import argparse
import asyncio
import json
import os
from collections import Counter

if __package__:
    from . import crux_pilot
    from .page_quality import is_interstitial
    from .pilot_sources import OUT, primary, prior_visits, saved_page
    from .wave_report import write
else:
    import crux_pilot
    from page_quality import is_interstitial
    from pilot_sources import OUT, primary, prior_visits, saved_page
    from wave_report import write


async def pages(targets, followups):
    prior = prior_visits(targets)
    for target in targets:
        host = target["host"]
        visit = primary(target) or prior.get(host)
        if not visit or visit["end"] in {"interrupted", "opt_out", "error", "replay_error"}:
            continue
        if len(visit["requests"]) == 2 and (page := await saved_page(visit["requests"][-1])):
            yield page
        work = followups.get(host, {}).get("work")
        if work and (page := await saved_page(work)):
            yield page


async def main(limit, include_work, refresh):
    if __package__:
        from .pilot_browser import SavedBrowser, replay_key
    else:
        from pilot_browser import SavedBrowser, replay_key

    followups = {}
    if include_work:
        if __package__:
            from .pilot_followup import load_results
        else:
            from pilot_followup import load_results
        followups = load_results()
    directory = OUT / "browser"
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    targets, _ = crux_pilot.plan()
    counts = Counter()
    async with SavedBrowser() as browser:
        async for page in pages(targets, followups):
            if (OUT / "STOP").exists() or (crux_pilot.OUT / "STOP").exists():
                break
            html, url = page.text, page.requested_url
            if is_interstitial(html):
                counts["withheld"] += 1
                continue
            path = directory / (replay_key(url, html) + ".json")
            if path.exists() and not refresh:
                counts["cached"] += 1
                continue
            result = await browser.observe(url, html)
            write(path, json.dumps(result, sort_keys=True) + "\n")
            counts["processed"] += 1
            counts["errors"] += bool(result.get("error"))
            if counts["processed"] % 25 == 0:
                print(dict(counts), flush=True)
            if counts["processed"] >= limit or counts["errors"] >= 10:
                break
    print(dict(counts))


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--limit", type=int, default=2000, choices=range(1, 2001), metavar="N")
    cli.add_argument("--include-work", action="store_true")
    cli.add_argument("--refresh", action="store_true", help="repeat only the local renders")
    args = cli.parse_args()
    os.umask(0o077)
    asyncio.run(main(args.limit, args.include_work, args.refresh))
