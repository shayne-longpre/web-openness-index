"""One landing-only comparison per reviewed site. No flags = offline."""

import argparse
import asyncio
import hashlib
import os
from collections import Counter
from datetime import UTC, datetime, timedelta
from itertools import pairwise
from urllib.parse import urlsplit

if __package__:
    from . import pilot_browser_evidence as evidence
    from . import pilot_canary as canary
    from . import pilot_pairs as pairs
    from .paired_browser import PairedBrowser, declared_assets
else:
    import pilot_browser_evidence as evidence
    import pilot_canary as canary
    import pilot_pairs as pairs
    from paired_browser import PairedBrowser, declared_assets

OUT = pairs.sources.OUT / "reader-check"
SLOTS = (992, 792, 842, 524)
PIN = "2d16ad91a009a8e7cd7b355d67e0c415a5b650a951dcd119039b337301a7975b"
RECOVERY = OUT.with_name("reader-recovery")
RECOVERY_PIN = "6d0f4d2b2a85152f519f4f5d06a1ce0664bc56deb8adb93c74aff0148f74e2f3"
STYLE_PIN = "198291a659b7f2711efb35583bbc6385fe702260716c76b6dca1ff2f867d8644"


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


def reviewed_recovery(targets, queue):
    """Only a prior recovery with a pinned, successful two-request receipt."""
    jobs = {}
    for host, original in pairs.recovery.plan().items():
        path = pairs.recovery.OUT / (host + ".json.gz")
        if original["sources"] != ["missing"] or path.is_symlink() or not path.is_file():
            continue
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        if digest != RECOVERY_PIN:
            continue
        saved = pairs.sources._read(path)
        (visit,) = saved["visits"]
        rules, page = visit["requests"]
        at = datetime.fromisoformat(page["at"])
        target = targets[host]
        if not (
            host not in queue
            and host == visit["host"] == saved["result"]["host"] == target["host"]
            and target["review_status"] == "prior_sample"
            and page["url"] == target["url"] == original["entry"] == f"https://{host}/"
            and rules["url"] == target["url"] + "robots.txt"
            and rules["status"] == page["status"] == 200
            and not any(r["truncated"] or r["error"] for r in (rules, page))
            and visit["end"] == "home"
            and at.tzinfo
            and datetime.now(UTC) - at >= timedelta(days=1)
        ):
            raise ValueError("unreviewed recovery landing")
        jobs[host] = dict(stage="paired", entry=target["url"], digest=digest, at=at)
    if len(jobs) != 1:
        raise ValueError("review changed recovery receipt")
    return jobs


def _load(jobs, directory, group, budget):
    results = canary.results(jobs, directory)
    for host, row in results.items():
        if "measurement" not in row:
            continue
        m = row["measurement"]
        if not (
            row["group"] == group
            and row["reader_method"] == "site-v3"
            and m["source"] == "paired"
            and m["sample"] == m["host"] == host
            and m["reader_method"] == row["reader_method"]
            and not m.get("work")
            and datetime.fromisoformat(m["at"]) > jobs[host]["at"]
            and len(row["dispatch"]) <= budget
            and not row["origin_changes"]
        ):
            raise ValueError("unexpected reader check")
    return results


def load(targets, queue):
    if not OUT.exists():
        return {}
    return _load(reviewed(targets, pairs.expansion(queue)), OUT, "reader_check", 8)


def load_recovery(targets, queue):
    if not RECOVERY.exists():
        return {}
    jobs = reviewed_recovery(targets, pairs.expansion(queue))
    rows = _load(jobs, RECOVERY, "reader_recovery", 3)
    for host, row in rows.items():
        if "measurement" not in row:
            continue
        dispatch = list(map(datetime.fromisoformat, row["dispatch"]))
        if (
            row["previous_at"] != jobs[host]["at"].isoformat()
            or row["rules_hops"]
            or not sum(s is not None for s in row["status"]) <= len(dispatch) <= len(row["status"])
            or len(row["status"]) > 3
            or any((b - a).total_seconds() < 10 for a, b in pairwise(dispatch))
            or (dispatch and dispatch[0] < jobs[host]["at"] + timedelta(days=1))
        ):
            raise ValueError("unexpected recovery comparison")
    summary(rows)  # Reject a mismatched page before it can enter the panel.
    return rows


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
        counts["complete"] += evidence.complete(pair) and evidence.complete(desktop)
    return counts


class _OneStyle(PairedBrowser):
    """Intersect the fresh document's asset plan with one reviewed same-origin CSS URL."""

    async def observe(self, page, fetch, *, max_assets, expanded_assets, inspect=None):
        assets = declared_assets(page, expanded_assets=True)
        allowed = {
            url
            for url, (kind, _) in assets.items()
            if kind == "stylesheet"
            and urlsplit(url).netloc == urlsplit(page.requested_url).netloc
            and hashlib.sha256(url.encode()).hexdigest() == STYLE_PIN
        }
        return await super().observe(
            page,
            fetch,
            max_assets=min(1, max_assets),
            expanded_assets=expanded_assets,
            cached_urls=allowed,
            inspect=inspect,
        )


async def collect(target, job, pace):
    recovery = job["digest"] == RECOVERY_PIN
    engine = _OneStyle if recovery else pairs.PairedBrowser
    if recovery and (
        pairs.CONFIG.max_redirects
        or pairs.CONFIG.transient_retry_limit
        or pairs.CONFIG.request_delay_seconds < 10
        or not pairs.follow._available(target["host"], target["host"])
        or any((d / "STOP").exists() for d in (OUT, pairs.recovery.OUT))
    ):
        raise SystemExit("Review the recovery holds and request limits before continuing.")
    async with (
        engine(user_agent=pairs.UA, compare_text=True, asset_policy="site", timeout=160) as browser,
        engine(desktop=True, compare_text=True, asset_policy="site", timeout=25) as desktop,
    ):
        row = await pairs.collect_one(
            target,
            "reader_recovery" if recovery else "reader_check",
            pace,
            browser,
            reuse=True,
            max_assets=6,
            trial=False,
            desktop=desktop,
            landing_only=True,
        )
        row["previous_digest"] = job["digest"]
        if recovery:
            row["previous_at"] = job["at"].isoformat()
        return row


async def run(limit, *, recovery=False):
    targets, queue = pairs.plan()
    queue = pairs.expansion(queue)
    jobs = (reviewed_recovery if recovery else reviewed)(targets, queue)
    await canary.run(limit, targets, queue, jobs, RECOVERY if recovery else OUT, collector=collect)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--through", type=int, default=0, choices=range(len(SLOTS) + 1))
    cli.add_argument("--recovery", action="store_true", help="one reviewed prior recovery")
    os.umask(0o077)
    args = cli.parse_args()
    asyncio.run(run(args.through, recovery=args.recovery))
