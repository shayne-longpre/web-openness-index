"""Recover the four pinned empty browser claims, never a live or newly lost job."""

import argparse
import asyncio
import hashlib
import os
import sqlite3
import time
from contextlib import closing
from datetime import UTC, datetime

from web_openness.politeness import politeness_key

if __package__:
    from . import pilot_canary as canary
    from . import pilot_pairs as pairs
else:
    import pilot_canary as canary
    import pilot_pairs as pairs

OUT = pairs.sources.OUT / "interruption-recovery"
STAGE = "interruption_recovery"
# Only the final claim lacked a reservation. The other three may have sent requests.
SLOTS = (221, 206, 215, 220)
WITNESSES = 215


def reviewed(targets, queue, original):
    names = list(queue)
    hosts = [names[i - 1] for i in SLOTS]
    # pairs.load() validates the exact host + nanosecond timestamps of all four.
    if {h for h, r in original.items() if r["end"] == "lost_browser_batch"} != set(hosts):
        raise ValueError("changed interruption claims")
    jobs = {}
    for host in hosts:
        at = datetime.fromtimestamp(original[host]["claimed"], UTC).isoformat()
        if targets[host]["url"] != f"https://{host}/" or targets[host]["host"] != host:
            raise ValueError("changed original interruption address")
        jobs[host] = dict(
            stage=STAGE,
            source="claim_only",
            entry=targets[host]["url"],
            at=at,
            digest=hashlib.sha256(f"{pairs.CRASH}:{host}:{at}".encode()).hexdigest(),
        )
    return jobs


def deadlines(jobs, original, done):
    """Audit the same persistent database, including its active WAL, without creating one."""
    path = pairs.CONFIG.politeness_db_path
    if (
        not path
        or path != canary.CONFIG.politeness_db_path
        or path.is_symlink()
        or not path.is_file()
    ):
        raise ValueError("missing original pacing ledger")
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        if db.execute("PRAGMA quick_check").fetchall() != [("ok",)]:
            raise ValueError("unhealthy pacing ledger")
        states = {
            domain: state
            for domain, *state in db.execute(
                "SELECT domain, updated_at, next_allowed_at, consecutive_failures, circuit_until "
                "FROM domain_politeness"
            )
        }

    # An empty or unrelated database cannot establish that we never sent the GET.
    unsent = next(iter(jobs))
    crash = datetime.fromisoformat(jobs[unsent]["at"])
    earlier = {
        politeness_key(row["entry"]): dispatch.timestamp()
        for row in original.values()
        if row.get("dispatch") and (dispatch := datetime.fromisoformat(row["dispatch"][0])) < crash
    }
    if len(earlier) != WITNESSES or any(
        key not in states or max(states[key][:2]) < stamp for key, stamp in earlier.items()
    ):
        raise ValueError("cannot verify pre-crash pacing history")
    waits = {}
    for host, job in jobs.items():
        if host in done:
            continue
        state = states.get(politeness_key(job["entry"]))
        claim = datetime.fromisoformat(job["at"]).timestamp()
        if host == unsent:
            # SiteClient commits the reservation before transport dispatch; this
            # store has no delete path. Only this reviewed absence waives the day.
            if state is not None:
                raise ValueError("unexpected reservation for the unsent job")
            waits[host] = claim
        else:
            if not state or state[0] < claim or state[2] or state[3]:
                raise ValueError("missing, stale or blocked interruption state")
            waits[host] = max(claim, state[0], state[1]) + 86400
    return waits


def preflight(jobs, original, done, limit):
    if any(
        original[h]["end"] != "lost_browser_batch"
        or datetime.fromtimestamp(original[h]["claimed"], UTC).isoformat() != job["at"]
        for h, job in jobs.items()
    ):
        raise ValueError("interruption claims changed during review")
    waits = deadlines(jobs, original, done)
    if any(waits.get(h, 0) > time.time() for h in list(jobs)[:limit]):
        raise SystemExit("The requested interruption recovery is still cooling down.")


def apply(extra, targets, queue):
    if OUT.exists():
        queue = pairs.expansion(queue)
        jobs = reviewed(targets, queue, pairs.load(queue))
        canary.apply(extra, jobs, OUT, previous="previous_loss")


async def run(limit):
    targets, queue = pairs.plan()
    queue = pairs.expansion(queue)
    original = pairs.load(queue)
    jobs = reviewed(targets, queue, original)
    if not limit:
        done = canary.results(jobs, OUT)
        waits = deadlines(jobs, original, done)
        ready = sum(d <= time.time() for d in waits.values())
        print(
            f"{len(done)} claimed, {ready} eligible after expansion, {len(waits) - ready} cooling."
        )
        if ready < len(waits):
            print("Last cooldown ends:", datetime.fromtimestamp(max(waits.values()), UTC))
        return
    await canary.run(limit, targets, queue, jobs, OUT, preflight=preflight)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--through", type=int, default=0, choices=range(5))
    os.umask(0o077)
    asyncio.run(run(cli.parse_args().through))
