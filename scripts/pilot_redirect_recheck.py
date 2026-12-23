"""Serial rechecks of pinned redirect stops. No --through = offline plan only."""

import argparse
import asyncio
import hashlib
import json
import os
from datetime import UTC, datetime, timedelta

if __package__:
    from . import pilot_canary as canary
    from . import pilot_pairs as pairs
else:
    import pilot_canary as canary
    import pilot_pairs as pairs

OUT = pairs.sources.OUT / "redirect-recheck"
STAGE = "redirect_recheck"
# First five eligible first visits in the frozen expansion, not five successes.
# Pin the original receipts themselves. No retained or reconstructed Location.
SLOTS = (10, 35, 42, 76, 128)
PIN = "f4634c0c5ae114b26067c682d206da023125d3ecbf79fecd361867134407a6c8"
LOCALE_PIN = "7da5e7cd7d24f96e7126cd6549bf0ecc1225a6c169525e2c7999efd1fa40f082"


def _verify(jobs, digest):
    if hashlib.sha256("\n".join(j["digest"] for j in jobs.values()).encode()).hexdigest() != digest:
        raise ValueError("redirect receipts changed; review before continuing")
    return jobs


def _cooldown(stamp):
    last = datetime.fromisoformat(stamp)
    if not last.tzinfo or last + timedelta(days=1) > datetime.now(UTC):
        raise ValueError("redirect cooldown has not elapsed")


def reviewed(targets, queue):
    jobs = {}
    names = list(queue)
    for slot in SLOTS:
        host = names[slot - 1]
        path = pairs.OUT / (host + ".json.gz")
        prior = pairs.sources._read(path)["result"]
        m = prior["measurement"]
        rules = prior["stops"] == ["alternate_rules_path"]
        status = m["rules_status"] if rules else m["page_status"]
        expected = [status] if rules else [m["rules_status"], status]
        if not (
            prior["host"] == m["host"] == m["sample"] == targets[host]["host"] == host
            and prior["entry"] == targets[host]["url"] == f"https://{host}/"
            and prior["stage"] == m["source"] == "paired"
            and prior["group"] == queue[host]
            and targets[host]["review_status"] in {"screened_out", "archive_only"}
            and not any(prior.get(k) for k in ("trial", "rules_hops", "origin_changes", "failures"))
            and prior["status"] == expected
            and status in {301, 302, 303, 307, 308}
            and (
                (rules and m["rules_outcome"] == "redirect" and prior["end"] == "rules_unknown")
                or (
                    prior["stops"] == ["unapproved_path_or_form"]
                    and m["rules_outcome"] in {"parsed", "empty", "missing"}
                    and m["page_outcome"] == "redirect"
                    and prior["end"] == "home"
                )
            )
        ):
            raise ValueError("not a reviewed first-visit redirect")
        _cooldown(prior["dispatch"][-1])
        jobs[host] = dict(
            stage=STAGE,
            source="paired",
            entry=prior["entry"],
            at=m["at"],
            stops=prior["stops"],
            digest=hashlib.sha256(path.read_bytes()).hexdigest(),
        )
    return _verify(jobs, PIN)


def locale_jobs(targets, queue):
    """Revisit only original, unrepeated query/fragment stops. Never guess the query."""
    jobs = {}
    with (pairs.sources.OUT / "matrix.jsonl").open() as stream:
        for m in map(json.loads, stream):
            if m.get("source") != "crux-wave-1" or "redirect" not in {
                m["rules_outcome"],
                m["page_outcome"],
            }:
                continue
            host = m["sample"]
            visit = pairs.sources.primary(targets[host])
            hop = visit["requests"][-1]
            if hop.get("redirect_stop") != "query_or_fragment":
                continue
            path = pairs.panel.OUT / (host + ".json.gz")
            raw = pairs.sources._read(path)
            prior = raw["result"]
            root = f"https://{host}/"
            rules = m["rules_outcome"] == "redirect"
            status = m["rules_status"] if rules else m["page_status"]
            if not (
                prior["host"] == visit["host"] == m["host"] == host
                and targets[host]["url"] == prior["entry"] == root
                and len(raw["visits"]) == 1
                and prior["status"] == ([status] if rules else [200, status])
                and len(prior["dispatch"]) == len(prior["status"])
                and (rules or m["rules_outcome"] == "parsed")
                and hop["url"] == root + ("robots.txt" if rules else "")
                and hop["status"] == status == 302
                and hop["at"] == m["at"]
                and not hop["truncated"]
                and not hop.get("safe_redirect")
                and hop["error"] == "TooManyRedirects"
                and host not in queue
                and not (pairs.recovery.OUT / path.name).exists()
            ):
                raise ValueError("not a first-visit locale candidate")
            _cooldown(prior["dispatch"][-1])
            jobs[host] = dict(
                stage=STAGE,
                source=m["source"],
                entry=root,
                at=m["at"],
                primary=dict(measurement=m),
                digest=hashlib.sha256(path.read_bytes()).hexdigest(),
            )
    return _verify(jobs, LOCALE_PIN)


def locale_directory():
    return OUT.with_name(OUT.name + "-locales")


def apply(extra, targets, queue):
    if OUT.exists():
        jobs = reviewed(targets, pairs.expansion(queue))
        canary.apply(extra, jobs, OUT, previous="previous_redirect")
    directory = locale_directory()
    if directory.exists():
        jobs = locale_jobs(targets, queue)
        if jobs.keys() & extra.keys():
            raise ValueError("overlapping locale recheck")
        canary.apply(extra, jobs, directory, previous="previous_redirect")


async def run(limit, *, locale=False):
    targets, queue = pairs.plan()
    queue = pairs.expansion(queue)
    jobs = locale_jobs(targets, queue) if locale else reviewed(targets, queue)
    await canary.run(limit, targets, queue, jobs, locale_directory() if locale else OUT)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--through", type=int, default=0, choices=range(8))
    cli.add_argument("--locale", action="store_true", help="seven first-wave query stops only")
    os.umask(0o077)
    args = cli.parse_args()
    asyncio.run(run(args.through, locale=args.locale))
