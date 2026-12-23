"""Collect the reviewed Chrome panel once. No arguments = rebuild reports offline."""

import argparse
import asyncio
import fcntl
import json
import os
import subprocess
import sys
from dataclasses import replace
from itertools import zip_longest
from pathlib import Path

from web_openness.domains import canonical_hostname, registrable_domain
from web_openness.site_catalog import digest

if __package__:
    from . import pilot_report
    from . import recover_redirects as runner
else:
    import pilot_report
    import recover_redirects as runner

ROOT = Path(__file__).resolve().parents[1]
SAMPLE = ROOT / "data/catalogs/crux-wave-1-v2.json"
SCREEN = SAMPLE.with_name("crux-wave-1-screening.txt")
OUT = ROOT / "data/validation/crux-wave-1"
# Empty claims left by the first canary's receipt writer. Never repeat them.
RETIRED = {"www.nu.nl", "www.eventim.de", "go2senkyo.com", "www.liverpool.com.mx"}
CONFIG = replace(
    runner.CONFIG,
    request_budget=5,
    max_response_bytes=4_000_000,
    max_politeness_wait_seconds=65,
    timeout_seconds=15,
    politeness_db_path=ROOT / "data/politeness.sqlite3",
)


def reviewed(targets, lines):
    """The review may narrow a pinned panel; it cannot introduce or change a URL."""
    rows, jobs, domains = [], {}, set()
    for target, line in zip(targets, lines, strict=True):
        host, decision = line.split()
        domain = target["domain"]
        if (
            host != target["host"]
            or canonical_hostname(host) != host
            or registrable_domain(host) != domain
            or domain in domains
            or host not in {domain, "www." + domain}
            or target["url"] != f"https://{host}/"
            or decision
            not in {"eligible", "archive_only", "prior_sample", "screened_out", "opt_out"}
        ):
            raise ValueError("invalid or duplicate reviewed address")
        domains.add(domain)
        if decision == "eligible":
            if (
                target["review_status"] != "needs_review"
                or target["hold_sources"]
                or target["tranco_overlap"]
            ):
                raise ValueError("attempt to override a hold or previous sample")
            jobs[host] = dict(
                stage="crux", entry=target["url"], max_hops=3, config=CONFIG, sources=["crux"]
            )
        rows.append({**target, "review_status": decision})
    # Interleave the fixed rank bands so a stopped run is not just the most popular sites.
    bands = {}
    for t in rows:
        if t["host"] in jobs:
            bands.setdefault(t["stratum_upper"], []).append(t["host"])
    return rows, {h: jobs[h] for group in zip_longest(*bands.values()) for h in group if h}


def plan():
    if digest(SAMPLE) != "336ecc22367d333d1cb00b1bb93df8d74f1b8e66048954c250267a8cf4777b03":
        raise ValueError("Chrome sample changed")
    if digest(SCREEN) != "cbce340cecee9751e5f742153843743515c6d637cafa9830c6c4929a2284d8cb":
        raise ValueError("review the changed screening decisions")
    return reviewed(json.loads(SAMPLE.read_bytes())["targets"], SCREEN.read_text().splitlines())


def checkpoints(jobs, results, limit):
    """A saved error or DNS failure is not a successful canary."""
    for n in (5, 25):
        if limit <= n:
            break
        batch = [results.get(h) for h in list(jobs)[:n]]
        if (
            len(batch) != n
            or any(
                not r or r["end"] in {"interrupted", "replay_error", "error"} or 429 in r["status"]
                for r in batch
            )
            or sum(any(r["status"]) for r in batch) < 0.8 * n
        ):
            raise SystemExit(f"Check the first {n} visits before expanding.")


async def run(limit):
    targets, jobs = plan()

    def report(results):
        pilot_report.publish(targets, results, OUT)

    await runner.collect(jobs, OUT, limit, report, labels={}, checks=checkpoints, retired=RETIRED)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--through", type=int, choices=(0, 5, 25, 1000), default=0)
    cli.add_argument("--background", action="store_true", help="one run, no recurring schedule")
    args = cli.parse_args()
    os.umask(0o077)
    OUT.mkdir(mode=0o700, exist_ok=True)
    if args.background:
        with (OUT / "collection.log").open("a") as log:
            child = subprocess.Popen(
                [sys.executable, str(Path(__file__).resolve()), "--through", str(args.through)],
                cwd=ROOT,
                start_new_session=True,
                stdin=subprocess.DEVNULL,
                stdout=log,
                stderr=subprocess.STDOUT,
            )
        print(f"Started PID {child.pid}; check {OUT / 'collection.log'}")
    else:
        with (runner.first_wave.OUT / ".lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            asyncio.run(run(args.through))
