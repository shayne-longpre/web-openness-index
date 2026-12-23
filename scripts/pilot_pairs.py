"""Schedule and resume the reviewed pilot queue. Each measurement lives in pilot_visit."""

import argparse
import asyncio
import fcntl
import gzip
import hashlib
import json
import os
import subprocess
import sys
from collections import Counter, defaultdict
from contextlib import AsyncExitStack
from itertools import zip_longest
from pathlib import Path

from web_openness.frame import selection_key
from web_openness.governance import CeaseList

if __package__:
    from . import crux_pilot as panel
    from . import pilot_external_assets as external
    from . import pilot_followup as follow
    from . import pilot_recovery as recovery
    from . import pilot_sources as sources
    from . import pilot_visit as visit
    from .paired_browser import PairedBrowser
    from .pilot_visit import NO_LIVE, UA, collect_one
else:
    import crux_pilot as panel
    import pilot_external_assets as external
    import pilot_followup as follow
    import pilot_recovery as recovery
    import pilot_sources as sources
    import pilot_visit as visit
    from paired_browser import PairedBrowser
    from pilot_visit import NO_LIVE, UA, collect_one

runner = panel.runner
CONFIG = visit.CONFIG
OUT = sources.OUT / "pairs"


def eligible(t, cease):
    """A topic or historical screen is not an operator opt-out."""
    return (
        t["review_status"] != "opt_out"
        and t["domain"] not in NO_LIVE
        and not cease.blocks(t["host"])
    )


def jobs(targets, profiles, matrix_rows, candidates, cease):
    """Deliberately sample hard cases. Keep every former category hold in the queue."""
    groups = defaultdict(list)
    for t, p, r in zip(targets, profiles, matrix_rows, strict=True):
        host = t["host"]
        if any(
            (x["sample"], x["domain"], x["review"]) != (host, t["domain"], t["review_status"])
            for x in (p, r)
        ):
            raise ValueError("mismatched sample")
        if not eligible(t, cease):
            continue
        if r["review"] in {"screened_out", "archive_only"}:
            kind = p["labels"]["function"]
            if kind in {"gambling", "adult"}:
                group = kind
            elif p["labels"]["topic"] in {"health", "finance", "government"}:
                group = "sensitive"
            else:
                group = r["review"]
        elif host in candidates:
            group = "redirect"
        elif r["outcome"] == "html":
            group = "comparison"
        else:
            continue  # No second approach after challenges, denials or rate limits.
        groups[group].append(host)
    order = (
        "comparison",
        "adult",
        "gambling",
        "sensitive",
        "redirect",
        "screened_out",
        "archive_only",
    )
    for group in order:
        groups[group].sort(key=lambda h: selection_key("paired-v1", h))
    return {
        host: group
        for batch in zip_longest(*(groups[g] for g in order))
        for group, host in zip(order, batch, strict=True)
        if host
    }


def plan():
    targets, _ = panel.plan()

    def load(name):
        return list(map(json.loads, (sources.OUT / name).read_text().splitlines()))

    rows = load("matrix.jsonl")
    candidates = runner.redirect_candidates(targets, rows)
    queue = jobs(
        targets, load("profiles.jsonl"), rows, candidates, CeaseList.load(runner.pilot.CEASE)
    )
    if recovery.OUT.exists():
        pending = remaining_connections(recovery.plan(), recovery.OUT)
        cease = CeaseList.load(runner.pilot.CEASE)
        by_host = {t["host"]: t for t in targets}
        if set(pending) & queue.keys() or any(not eligible(by_host[h], cease) for h in pending):
            raise ValueError("connection retries overlap the expansion")
        queue.update(dict.fromkeys(pending, "connection"))
    return {t["host"]: t for t in targets}, queue


def remaining_connections(cohort, directory):
    """A fixed, independently reviewed set; never repeat a previous recovery claim."""
    done = runner.load_results(cohort, directory)
    if len(done) < 25:
        return []
    pending = [
        h for h, job in cohort.items() if h not in done and job["sources"] == ["web_transport"]
    ]
    if pending and hashlib.sha256("\n".join(sorted(pending)).encode()).hexdigest() != (
        "15c1005c2900782a851e1221ecf14edab14d77f52874b83788f00599bec95940"
    ):
        raise ValueError("review changes to the remaining connections")
    return pending


OUTAGE = "ee728e98205b96a84f6834dacdcd76d309b9cdaf7c8cf2a8fd9e2ef89f366b4f"
# Reviewed after the Dec 22 Playwright failure. Bind empty claims to both name
# and timestamp; these are four losses, not four new opportunities to fetch.
CRASH = "3e3e6f4ad9709297d08285174539d1f8f05fc3ec00b0d421edc06ee00dc6d792"
# Two complete HTTP receipts skipped rendering during the classifier fix.
# Only these exact files have been reviewed. Never repeat them.
REVIEWED_REPLAYS = {
    "e18f5d751e19fd373f918dcd7155fd9822230adfd2a59abb4d3231f372967d24",
    "f08d06ede614dadaae72035ca9a64d37393d117560da47677e14f7549da33208",
}


def outage_hosts(records):
    """Only the reviewed pre-dispatch resolver outage, never a denial or a sent GET."""
    hosts = []
    for h, row in records.items():
        m = row.get("measurement", {})
        if (
            m.get("at", "").startswith("2026-12-20T19:44:40.")
            and m.get("rules_gap") == "rules_DNSNoAddress"
            and m.get("page_outcome") == "not_attempted"
            and row["dispatch"] == []
            and row["status"] == [None]
            and row["end"] == "rules_unknown"
        ):
            hosts.append(h)
    if hashlib.sha256("\n".join(sorted(hosts)).encode()).hexdigest() != OUTAGE:
        raise ValueError("outage receipts changed; review before retrying")
    return hosts


def load(queue, *, repair=False):
    jobs = {h: dict(stage="paired", entry=f"https://{h}/") for h in queue}
    rows = runner.load_results(jobs, OUT)
    for h, row in rows.items():
        row.pop("reviewed_replay", None)
        if row["end"] == "replay_error" and row.get("error") == "TypeError":
            digest = hashlib.sha256((OUT / (h + ".json.gz")).read_bytes()).hexdigest()
            if digest in REVIEWED_REPLAYS:
                row["reviewed_replay"] = True
    lost = {
        h: (OUT / (h + ".json.gz")).stat() for h, row in rows.items() if row["end"] == "interrupted"
    }
    batch = {
        h: s for h, s in lost.items() if not s.st_size and s.st_mtime_ns <= 1797965411542060380
    }
    stamps = sorted(f"{h}:{s.st_mtime_ns}" for h, s in batch.items())
    if len(stamps) == 4 and hashlib.sha256("\n".join(stamps).encode()).hexdigest() == CRASH:
        for h, stat in batch.items():
            rows[h].update(end="lost_browser_batch", group=queue[h], claimed=stat.st_mtime)
    directory = OUT / "dns-repair"
    if repair or directory.exists():
        if directory.is_symlink():
            raise ValueError("invalid repair directory")
        hosts = outage_hosts(rows)
        repaired = runner.load_results({h: jobs[h] for h in hosts}, directory)
        if repair:
            return {h: queue[h] for h in hosts}, repaired
        for h, row in repaired.items():
            if row["end"] != "interrupted" and row.get("group") != queue[h]:
                raise ValueError("unexpected repair group")
            row["outage_recheck"] = True
            rows[h] = row
    return rows


def validate_budget(queue, results, limit):
    """The launch budget is separate from eligibility. Review every subsequent batch."""
    if not 1 <= limit <= len(queue):
        raise ValueError("budget outside the eligible panel")
    panel.checkpoints(queue, results, limit)
    repaired = [r for r in results.values() if r.get("outage_recheck")]
    if repaired and (
        len(repaired) != 5
        or sum(any(r["status"]) for r in repaired) < 4
        or any(
            429 in r["status"] or r["end"] in {"interrupted", "error", "replay_error"}
            for r in repaired
        )
    ):
        raise SystemExit("Review the five outage rechecks before continuing.")
    prior = [results[h] for h in list(queue)[:limit] if h in results]
    if limit > 50 and (
        not all(h in results for h in list(queue)[:50])
        or limit - len(prior) > 50
        or sum(any(r["status"]) for r in prior[-50:]) < 40
        or any(
            row["end"] in {"interrupted", "error"}
            or (row["end"] == "replay_error" and not row.get("reviewed_replay"))
            or 429 in row["status"]
            for row in prior[-50:]
        )
    ):
        raise SystemExit("Check the latest 50 visits and advance by up to 50 at a time.")


def expansion(queue):
    """Preserve the pilot canaries, then fill unvisited sites and eligible redirects only."""
    first = list(queue)[:50]
    new = [h for h in list(queue)[50:] if queue[h] not in {"comparison", "connection"}]
    digest = hashlib.sha256("\n".join(new).encode()).hexdigest()
    if digest != "9238fa5550ed4336aa1a90426f8fbfb2ecf9bec3808dcb5185dcd2ea0248f7c5":
        raise ValueError("review changes to the expansion roster")
    # Only after the next 50 demonstrate transport health. The same HTTP and STOP
    # gates apply as for the rest of the expansion.
    retries = [h for h in queue if queue[h] == "connection"]
    return {h: queue[h] for h in first + new[:50] + retries + new[50:]}


def trial_hosts(queue):
    """Next 50 scheduled domains, selected before we know what they return."""
    hosts = list(queue)[221:271]
    if hashlib.sha256("\n".join(hosts).encode()).hexdigest() != (
        "a260097ddaa33100129c0e86bad7cb11f69f485e8f522b9040742e29e2cd34bb"
    ):
        raise ValueError("review browser comparison panel")
    return set(hosts)


def next_checkpoint(queue, results):
    """For the fixed expansion only. Stop at a gap, never repeat a claim."""
    n = len(results)
    if n < 100 or set(results) != set(list(queue)[:n]):
        raise SystemExit("Inspect the first 100 receipts or a gap in the sequence.")
    validate_budget(queue, results, n)
    # Publish the controlled comparison as soon as its 50th site finishes.
    return min(n + 25, len(queue), 271) if n < 271 else min(n + 25, len(queue))


def reviewed_limit(manifest, targets, queue, results, checkpoint):
    """A review can narrow the next batch, never add hosts, skip ahead or reopen claims."""
    hosts = {origin.removeprefix("https://") for origin in manifest.pins}
    if not hosts <= queue.keys() or any(targets[h]["url"] != f"https://{h}/" for h in hosts):
        raise SystemExit("Reviewed origins must be exact entries on the frozen roster.")
    pending = hosts - results.keys()
    limit = len(results) + len(pending)
    if limit > checkpoint or pending != set(list(queue)[len(results) : limit]):
        raise SystemExit("Review only consecutive unclaimed slots up to the next checkpoint.")
    return limit


def progress():
    """Read the existing web lock and receipts without claiming jobs or making requests."""
    queue = expansion(plan()[1])
    lock = runner.first_wave.OUT / ".lock"
    active = False
    if lock.exists():
        with lock.open("r") as stream:
            try:
                fcntl.flock(stream, fcntl.LOCK_SH | fcntl.LOCK_NB)
            except BlockingIOError:
                active = True
    rows = load(queue)
    unfinished = sum(r["end"] == "interrupted" for r in rows.values())
    lost = sum(r["end"] == "lost_browser_batch" for r in rows.values())
    state = "Web collector active" if active else "Web collector idle"
    count = f"{len(rows) - unfinished - lost}/{len(queue)} follow-ups recorded"
    pending = f"{unfinished} " + ("in flight or interrupted" if active else "interrupted")
    summary = f"{state}: {count}, {pending}, {len(queue) - len(rows)} unclaimed."
    if lost:
        summary += f" {lost} original interruptions; recoveries tracked in the scorecard."
    if follow._paused() or (OUT / "STOP").exists():
        return summary + " STOP set."
    if not active and len(rows) >= 100:
        try:
            next_checkpoint(queue, rows)
        except SystemExit as why:
            return f"{summary} {why}"
    return summary


async def run(
    limit,
    *,
    remaining=False,
    finish=False,
    repair=False,
    reader=False,
    enhanced=False,
    reviewed_assets=None,
):
    if reviewed_assets is not None and not enhanced:
        raise SystemExit("--reviewed-assets requires --finish --reader --enhanced")
    if enhanced and (not reader or not finish or not remaining or repair or limit):
        raise SystemExit("--enhanced requires --finish --reader")
    browser_options = dict(asset_policy="critical" if enhanced else "fifo")
    if reviewed_assets is not None:
        manifest = external.load(reviewed_assets)
        browser_options.update(asset_policy="reviewed", external_assets=manifest)
    targets, queue = plan()
    print("Eligible:", dict(Counter(queue.values())), flush=True)
    if remaining:
        queue = expansion(queue)
        print("Follow-up roster including original 50:", len(queue), flush=True)
    if not limit and not finish and not repair:
        return
    OUT.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (runner.first_wave.OUT / ".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        directory = OUT
        if repair:
            queue, results = load(queue, repair=True)
            directory = OUT / "dns-repair"
            directory.mkdir(mode=0o700, exist_ok=True)
            limit = len(queue)
        else:
            results = load(queue)
        if finish:
            if __package__:
                from .pilot_update import report
            else:
                from pilot_update import report

            limit = next_checkpoint(queue, results)
        if reader and (not finish or len(results) < 271):
            raise SystemExit("Reader comparison requires a completed 50-site trial.")
        if reviewed_assets is not None:
            limit = reviewed_limit(manifest, targets, queue, results, limit)
        if enhanced and len(results) == limit:
            print("No unclaimed reader slots. No requests.")
            return
        trial = trial_hosts(queue) if finish else set()
        validate_budget(queue, results, limit)
        pace = follow.FollowupPace(directory, interval=2.75)
        failures = runner.restore_pacing(pace, results)
        # Distinct publishers may share one library host. Let the first visit's
        # robots delay or Retry-After reach the pacing store before the next.
        slots = asyncio.Semaphore(1 if reviewed_assets is not None else 3)
        stop = directory / "STOP"
        if follow._paused() or stop.exists() or (OUT / "STOP").exists():
            raise SystemExit("STOP set; inspect receipts before resuming.")

        async def one(host, group):
            nonlocal failures
            async with slots:
                if host in results or follow._paused() or stop.exists() or pace.limits >= 2:
                    return
                path = directory / (host + ".json.gz")
                with path.open("xb") as stream:
                    row = await collect_one(
                        targets[host],
                        group,
                        pace,
                        browser,
                        reuse=remaining,
                        max_assets=6 if remaining else 3,
                        trial=host in trial if finish else None,
                        desktop=desktop,
                    )
                    stream.write(gzip.compress(json.dumps({"result": row}).encode(), mtime=0))
                results[host] = row
                failures = 0 if any(row["status"]) else failures + 1
                if failures >= 10 or pace.limits >= 2:
                    stop.touch()
                print(
                    len(results),
                    row["end"],
                    row["status"],
                    (row.get("pair") or {}).get("outcome"),
                    flush=True,
                )

        while True:
            pending = [h for h in list(queue)[:limit] if h not in results]
            # Dispose of Playwright's connection and route objects between small
            # batches. No in-flight page shares a process with the next batch.
            for start in range(0, len(pending), 6):
                if follow._paused() or stop.exists() or pace.limits >= 2:
                    break
                async with AsyncExitStack() as stack:
                    browser = await stack.enter_async_context(
                        PairedBrowser(
                            user_agent=UA,
                            timeout=200,
                            compare_text=reader,
                            **browser_options,
                        )
                    )
                    desktop = None
                    if reader:
                        desktop = await stack.enter_async_context(
                            PairedBrowser(
                                desktop=True,
                                timeout=150,
                                compare_text=True,
                                **browser_options,
                            )
                        )
                    async with asyncio.TaskGroup() as group:
                        for host in pending[start : start + 6]:
                            group.create_task(one(host, queue[host]))
            if not finish:
                return
            await report(True)
            if len(results) != limit or follow._paused() or stop.exists():
                raise SystemExit("Collection paused. Inspect the last checkpoint.")
            if reviewed_assets is not None:
                print("Reviewed landings complete.", flush=True)
                return
            limit = next_checkpoint(queue, results)
            if len(results) == limit:
                print("Expansion complete.", flush=True)
                return


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    budget = cli.add_mutually_exclusive_group()
    budget.add_argument("--status", action="store_true", help="show follow-up progress offline")
    budget.add_argument("--through", type=int, default=0, help="cumulative reviewed visit limit")
    budget.add_argument(
        "--repair-dns", action="store_true", help="recover the five unsent requests"
    )
    budget.add_argument(
        "--finish", action="store_true", help="finish the pinned remainder in batches of 25"
    )
    cli.add_argument("--background", action="store_true", help="one finite run; requires --finish")
    cli.add_argument(
        "--reader", action="store_true", help="compare installed Chrome on unvisited sites"
    )
    cli.add_argument(
        "--enhanced",
        action="store_true",
        help="prioritize critical files and sample typed links on unclaimed reader slots only",
    )
    cli.add_argument(
        "--reviewed-assets",
        type=Path,
        metavar="FILE",
        help="limit enhanced collection to reviewed consecutive landings; no work pages",
    )
    cli.add_argument("--remaining", action="store_true", help="exclude repeat comparisons")
    os.umask(0o077)
    args = cli.parse_args()
    if args.reviewed_assets is not None and (not args.enhanced or args.background):
        cli.error("--reviewed-assets requires foreground --finish --reader --enhanced")
    if args.enhanced and not (args.finish and args.reader):
        cli.error("--enhanced requires --finish --reader")
    if args.background:
        if not args.finish:
            cli.error("--background requires --finish")
        with (OUT / "expansion.log").open("a") as log:
            child = subprocess.Popen(
                [sys.executable, "-u", str(Path(__file__).resolve()), "--finish"]
                + (["--reader"] if args.reader else [])
                + (["--enhanced"] if args.enhanced else []),
                cwd=panel.ROOT,
                start_new_session=True,
                stdin=subprocess.DEVNULL,
                stdout=log,
                stderr=subprocess.STDOUT,
            )
        print(f"Started PID {child.pid}; check {OUT / 'expansion.log'}")
    elif args.status:
        print(progress())
    else:
        asyncio.run(
            run(
                args.through,
                remaining=args.remaining or args.finish or args.repair_dns,
                finish=args.finish,
                repair=args.repair_dns,
                reader=args.reader,
                enhanced=args.enhanced,
                reviewed_assets=args.reviewed_assets,
            )
        )
