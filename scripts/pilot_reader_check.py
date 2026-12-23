"""One landing-only comparison per reviewed site. No flags = offline."""

import argparse
import asyncio
import hashlib
import os
from collections import Counter
from datetime import UTC, datetime, timedelta

if __package__:
    from . import pilot_canary as canary
    from . import pilot_pairs as pairs
else:
    import pilot_canary as canary
    import pilot_pairs as pairs

OUT = pairs.sources.OUT / "reader-check"
SLOTS = (992, 792, 842, 524)
PIN = "2d16ad91a009a8e7cd7b355d67e0c415a5b650a951dcd119039b337301a7975b"


def reviewed(targets, queue):
    """Four small original pages with no earlier asset, work or paired visit."""
    jobs = {}
    digests = hashlib.sha256()
    previous = pairs.follow.load_results()
    for slot in SLOTS:
        host = list(targets)[slot - 1]
        t = targets[host]
        visit = pairs.sources.primary(t)
        old = previous[host]
        if not (
            host not in queue
            and visit
            and visit["host"] == host
            and visit["end"] == "home"
            and not visit["redirects"]
            and [v["status"] for v in visit["requests"]] == [200, 200]
            and visit["requests"][-1]["url"] == t["url"] == f"https://{host}/"
            and old["end"] == "dns"
            and not old["status"]
            and not (pairs.sources.OUT / "assets" / (host + ".json.gz")).exists()
        ):
            raise ValueError("ineligible browser check")
        path = pairs.panel.OUT / (host + ".json.gz")
        digest = hashlib.sha256(path.read_bytes())
        digests.update(digest.digest())
        at = datetime.fromisoformat(visit["requests"][-1]["at"])
        if datetime.now(UTC) - at < timedelta(days=1):
            raise ValueError("wait a day before the browser check")
        jobs[host] = dict(stage="paired", entry=t["url"], digest=digest.hexdigest(), at=at)
    if digests.hexdigest() != PIN:
        raise ValueError("review changed landing receipts")
    return jobs


def load(targets, queue):
    if not OUT.exists():
        return {}
    jobs = reviewed(targets, pairs.expansion(queue))
    results = canary.results(jobs, OUT)
    for host, row in results.items():
        if "measurement" not in row:
            continue
        m = row["measurement"]
        if not (
            row["group"] == "reader_check"
            and row["reader_method"] == "site-v3"
            and m["sample"] == m["host"] == host
            and m["reader_method"] == row["reader_method"]
            and not m.get("work")
            and datetime.fromisoformat(m["at"]) > jobs[host]["at"]
            and len(row["dispatch"]) <= 8
            and not row["origin_changes"]
        ):
            raise ValueError("unexpected reader check")
    return results


def summary(results):
    counts = Counter()
    for row in results.values():
        counts["sites"] += 1
        counts["requests"] += len(row["dispatch"])
        counts["limited"] += row["status"].count(429)
        pair = row.get("pair") or {}
        desktop = pair.get("desktop") or {}
        if not desktop or desktop.get("error") or pair.get("error"):
            continue
        m = row["measurement"]
        if not (
            pair.get("sha256")
            and pair["sha256"] == desktop.get("sha256") == m["html_sha256"]
            and pair["crawler_at"] == m["at"]
        ):
            raise ValueError("reader checks need the same response")
        counts["matched"] += 1
        if pair["visible_text_chars"] or desktop["visible_text_chars"]:
            counts["comparable"] += 1
            counts["equal"] += desktop["same_text"]
        counts["complete"] += pair["complete"] and desktop["complete"]
    return counts


async def collect(target, job, pace):
    async with (
        pairs.PairedBrowser(
            user_agent=pairs.UA, compare_text=True, asset_policy="site", timeout=160
        ) as browser,
        pairs.PairedBrowser(
            desktop=True, compare_text=True, asset_policy="site", timeout=25
        ) as desktop,
    ):
        row = await pairs.collect_one(
            target,
            "reader_check",
            pace,
            browser,
            reuse=True,
            max_assets=6,
            trial=False,
            desktop=desktop,
            landing_only=True,
        )
        row["previous_digest"] = job["digest"]
        return row


async def run(limit):
    targets, queue = pairs.plan()
    queue = pairs.expansion(queue)
    await canary.run(limit, targets, queue, reviewed(targets, queue), OUT, collector=collect)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--through", type=int, default=0, choices=range(len(SLOTS) + 1))
    os.umask(0o077)
    asyncio.run(run(cli.parse_args().through))
