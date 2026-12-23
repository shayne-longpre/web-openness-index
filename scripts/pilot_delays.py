"""Finish two verified policy-only visits. Recheck rules, then wait the full interval."""

import argparse
import asyncio
import hashlib
import json
import os
from dataclasses import replace

if __package__:
    from . import pilot_canary as canary
else:
    import pilot_canary as canary

pairs = canary.pairs
OUT = pairs.sources.OUT / "delay-recovery"
CONFIG = replace(canary.CONFIG, max_politeness_wait_seconds=185, domain_timeout_seconds=600)
PIN = "a78c0788ca15144d40ff29354e4fdbd125eaaadc7a59f4567360c509b01159c6"


def reviewed(targets, queue):
    """A known unsent page is not a retry of a refusal, failed connection or timed-out GET."""
    jobs = {}
    saved = pairs.load(queue)
    prior = pairs.sources.prior_visits(targets.values())
    with (pairs.sources.OUT / "panel.jsonl").open() as stream:
        for index, row in enumerate(map(json.loads, stream), 1):
            if index not in {352, 621}:
                continue
            host = row["sample"]
            original = saved.get(host)
            receipt = original or prior[host]
            m = original["measurement"] if original else row["project"]
            root = "https://" + host + "/"
            if not (
                m["outcome"] == "DomainDeferred"
                and m["page_status"] is None
                and m["host"] == m["sample"] == host
                and targets[host]["url"] == root
                and m["rules_outcome"] == "parsed"
                and m["rules_status"] == 200
            ):
                raise ValueError("not a deferred homepage")
            if original:
                if (
                    len(original["dispatch"]) != 1
                    or original["status"] != [200, None]
                    or original["origin_changes"]
                    or original["rules_hops"]
                    or original["stops"]
                    or original["entry"] != root
                ):
                    raise ValueError("unexpected deferred dispatch")
            else:
                policy, page = receipt["requests"]
                if (
                    policy["url"] != root + "robots.txt"
                    or page["url"] != root
                    or page["status"] is not None
                    or page["error"] != "DomainDeferred"
                    or page["at"] != m["at"]
                ):
                    raise ValueError("unexpected original deferral")
            jobs[host] = dict(
                stage="delay_recovery",
                source=m["source"],
                entry=root,
                at=m["at"],
                stops=receipt.get("stops"),
                config=CONFIG,
                primary=None if original else dict(measurement=m),
                digest=hashlib.sha256(json.dumps(receipt, sort_keys=True).encode()).hexdigest(),
            )
    if hashlib.sha256("\n".join(j["digest"] for j in jobs.values()).encode()).hexdigest() != PIN:
        raise ValueError("deferred receipts changed")
    return jobs


def apply(extra, targets, queue):
    if OUT.exists():
        jobs = reviewed(targets, pairs.expansion(queue))
        canary.apply(extra, jobs, OUT, previous="previous_delay")


async def run(limit):
    targets, queue = pairs.plan()
    queue = pairs.expansion(queue)
    await canary.run(limit, targets, queue, reviewed(targets, queue), OUT)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--through", type=int, default=0, choices=range(3))
    os.umask(0o077)
    asyncio.run(run(cli.parse_args().through))
