"""Serial, one-shot policy and page checks for small, explicitly reviewed cohorts."""

import fcntl
import gzip
import json
import time
from dataclasses import replace
from datetime import datetime

if __package__:
    from . import pilot_pairs as pairs
else:
    import pilot_pairs as pairs

runner = pairs.runner
CONFIG = replace(pairs.panel.CONFIG, request_budget=4)


def results(jobs, directory):
    if directory.is_symlink():
        raise ValueError("unexpected canary directory link")
    rows = runner.load_results(jobs, directory)
    if set(rows) != set(list(jobs)[: len(rows)]):
        raise ValueError("gap in canary claims")
    for host, row in rows.items():
        if row["end"] == "interrupted":
            if "measurement" in row:
                raise ValueError("interrupted recheck has a measurement")
        elif row.get("previous_digest") != jobs[host]["digest"]:
            raise ValueError("recheck belongs to a different original visit")
        elif "measurement" in row and (validate := jobs[host].get("validate")):
            validate(row, jobs[host])
    return rows


def apply(extra, jobs, directory, *, previous):
    """Replace one visit, retaining its predecessor as a separate record."""
    for host, row in results(jobs, directory).items():
        if "measurement" not in row:
            continue
        m, job = row["measurement"], jobs[host]
        old = extra.get(host) or job.get("primary")
        stage = "page" if row["end"] in {"home", "landing_excluded"} else "rules"
        if not (
            old
            and old["measurement"]["at"] == job["at"]
            and old["measurement"]["source"] == job["source"]
            and old.get("stops") == job.get("stops")
            and m["source"] == job["stage"]
            and m["sample"] == host
            and datetime.fromisoformat(m["at"]) > datetime.fromisoformat(job["at"])
            and row["status"][-1] == m[stage + "_status"]
        ):
            raise ValueError("recheck does not match the panel")
        extra[host] = dict(group=job["stage"], measurement=m, stops=row["stops"])
        if not job.get("primary"):
            extra[host][previous] = old


def paused(directory):
    return pairs.follow._paused() or (pairs.OUT / "STOP").exists() or (directory / "STOP").exists()


class Pace(pairs.follow.FollowupPace):
    async def wait(self):
        await super().wait()
        if paused(self.directory):
            raise runner.pilot.PilotStopped


async def collect(target, job, pace):
    captures = []
    row = await runner.recover(
        target["host"],
        job["stage"],
        pace,
        captures=captures,
        entry=job["entry"],
        max_hops=job.get("max_hops", 2),
        config=job.get("config", CONFIG),
        expanded_redirects=True,
    )
    row.update(entry=job["entry"], previous_digest=job["digest"])
    row["stops"] = [o["redirect_stop"] for o in row.pop("observations") if o.get("redirect_stop")]
    if row["end"] not in {"opt_out", "interrupted", "error", "replay_error"}:
        visit = pairs.sources._visit(captures[-1], job["stage"])
        row["measurement"] = await pairs.visit.score(target, visit)
        if job.get("retain_capture"):
            row["capture"] = captures[-1]
    return row


async def run(limit, targets, queue, jobs, directory, *, preflight=None, collector=None):
    if not limit:
        print(
            f"{len(jobs)} reviewed sources, {len(results(jobs, directory))} claimed. No requests."
        )
        return
    if not 1 <= limit <= len(jobs):
        raise ValueError("outside canary budget")
    with (runner.first_wave.OUT / ".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        original = pairs.load(queue)
        if len(original) != len(queue) or pairs.next_checkpoint(queue, original) != len(queue):
            raise SystemExit("Complete and review the expansion before rechecking.")
        directory.mkdir(exist_ok=True, mode=0o700)
        done = results(jobs, directory)
        if preflight:
            preflight(jobs, original, done, limit)
        pace = Pace(directory, interval=2.75)
        runner.restore_pacing(pace, done)
        pace.next_start = max(pace.next_start, time.monotonic() + pace.interval)
        for host in list(jobs)[:limit]:
            if host in done:
                row = done[host]
            else:
                cease = pairs.CeaseList.load(runner.pilot.CEASE)
                if paused(directory) or not pairs.eligible(targets[host], cease):
                    raise SystemExit("Canary paused; review before continuing.")
                with (directory / (host + ".json.gz")).open("xb") as stream:
                    row = await (collector or collect)(targets[host], jobs[host], pace)
                    stream.write(gzip.compress(json.dumps({"result": row}).encode(), mtime=0))
                print(row["end"], row["status"], flush=True)
            if "measurement" not in row or any(
                s is None or s == 429 or s >= 500 for s in row["status"]
            ):
                raise SystemExit("Inspect the canary before continuing.")
