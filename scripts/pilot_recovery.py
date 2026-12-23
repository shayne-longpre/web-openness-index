"""One bounded recovery wave. Never unlock, replace or retry an existing claim."""

import argparse
import asyncio
import fcntl
import json
import os
import time
from collections import Counter
from datetime import datetime

if __package__:
    from . import crux_pilot as panel
    from . import pilot_followup, pilot_sources
else:
    import crux_pilot as panel
    import pilot_followup
    import pilot_sources

runner = panel.runner
OUT = pilot_sources.OUT / "recovery"
TRANSIENT = {"RemoteProtocolError", "ReadTimeout", "ConnectTimeout", "ConnectError"}


def gaps(targets, rows):
    """Repair missing visits first; an HTTP refusal or exclusion is not a failed attempt."""
    tasks = {}
    for target, row in zip(targets, rows, strict=True):
        host = target["host"]
        if (host, target["review_status"]) != (row["sample"], row["review"]):
            raise ValueError("different sample")
        if row["review"] not in {"eligible", "prior_sample"}:
            continue
        if row["outcome"] == "interrupted" and not row["measured"]:
            claim = panel.OUT / (host + ".json.gz")
            if (
                host not in panel.RETIRED
                or claim.is_symlink()
                or not claim.is_file()
                or claim.stat().st_size
                or time.time() - claim.stat().st_mtime < 86400
            ):
                raise ValueError("only reviewed, day-old empty claims can be retried")
            tasks[host] = "interrupted"
        elif not row["measured"] and row["outcome"] == row["review"] == "prior_sample":
            tasks[host] = "missing"
        elif (
            row.get("rules_outcome") in {"transport_error", "timeout"}
            and row.get("rules_gap", "").removeprefix("rules_") in TRANSIENT
        ) or (
            row.get("page_outcome") in {"transport_error", "timeout"}
            and row["outcome"] in TRANSIENT
        ):
            # A DNS finding doesn't mean a web response arrived. Keep the initial
            # no-data cohort first and recheck interrupted connections only once.
            stamp = datetime.fromisoformat(row["at"])
            if not stamp.tzinfo or time.time() - stamp.timestamp() < 86400:
                continue
            tasks[host] = "web_transport" if row["measured"] else "transport"
    return dict(sorted(tasks.items(), key=lambda x: x[1]))


def plan():
    targets, _ = panel.plan()
    rows = list(map(json.loads, (pilot_sources.OUT / "matrix.jsonl").read_text().splitlines()))
    return {
        host: dict(
            stage="recovery",
            entry=f"https://{host}/",
            max_hops=3,
            expanded_redirects=True,
            config=panel.CONFIG,
            sources=[reason],
        )
        for host, reason in gaps(targets, rows).items()
    }


async def run(limit):
    jobs = plan()
    print("Eligible by reason:", dict(Counter(j["sources"][0] for j in jobs.values())), flush=True)
    if not limit:
        return
    if not 1 <= limit <= len(jobs) or pilot_followup._paused():
        raise SystemExit("Invalid recovery budget or STOP set.")
    OUT.mkdir(mode=0o700, exist_ok=True)
    with (runner.first_wave.OUT / ".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        await runner.collect(
            jobs,
            OUT,
            limit,
            lambda rows: print(
                "Recovery outcomes:", dict(Counter(r["end"] for r in rows.values())), flush=True
            ),
            labels={},
            checks=panel.checkpoints,
        )


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--through", type=int, default=0)
    os.umask(0o077)
    asyncio.run(run(cli.parse_args().through))
