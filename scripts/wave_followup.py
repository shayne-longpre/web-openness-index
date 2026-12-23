"""Recover only actionable gaps in the frozen 1,000-domain study. Default: offline."""

import argparse
import asyncio
import fcntl
import gzip
import hashlib
import json
import os
from collections import Counter
from dataclasses import replace
from types import SimpleNamespace

from web_openness.probes.provider_signals import challenge_actions
from web_openness.probes.robots import _looks_like_robots
from web_openness.redirects import recovery_url
from web_openness.site_catalog import digest

if __package__:
    from . import recover_redirects as prior
    from . import recovery_report, site_frame, wave_dns, wave_outcomes
else:
    import recover_redirects as prior
    import recovery_report
    import site_frame
    import wave_dns
    import wave_outcomes

OUT = wave_dns.OUT
PREVIOUS = prior.OUT / "recovered.jsonl"
CONFIG = replace(prior.CONFIG, request_budget=8, max_politeness_wait_seconds=65)
CRUX_CHECKSUM = "64f7451e43ec42940bc21f2b76c6b185e00fe3ff30625e107e6286b245f8e062"


def select(host, rows, last, candidate, *, address=None):
    """An incomplete page alone is not a reason to try another address."""
    if any(
        r["end"] not in {"rules_unknown", "home"}
        or r.get("home", {}).get("result") in {"html", "challenge_or_ambiguous", "other_http"}
        or r.get("rules") in {"other_http", "challenge_or_ambiguous"}
        for r in rows
    ):
        return None
    row = rows[-1]
    if row.get("rules") == "URLSafetyError" and address != "DNSNoAddress":
        return None
    root = "https://" + row["host"] + "/"
    home = row.get("home", {}).get("result")
    expected = root + (row.get("landing", "/")[1:] if home else "robots.txt")
    if last["url"] != expected or last["status"] != row["status"][-1]:
        raise ValueError("inconsistent receipt")
    response = SimpleNamespace(headers=last["headers"], status_code=last["status"])
    if challenge_actions(response) != []:
        return None
    config = CONFIG
    entry = root
    if last["status"] in {301, 302, 303, 307, 308} and (
        last["truncated"] or last["error"] != "TooManyRedirects"
    ):
        return None
    if home == "redirect" and last.get("safe_redirect"):
        entry = last["safe_redirect"]
        if recovery_url(last["url"], entry) != entry:
            raise ValueError("unapproved saved redirect")
        stage = "saved_landing"
    elif candidate:
        stage = "browser_origin" if "crux" in candidate["sources"] else "directory_root"
        entry = candidate["url"]
    elif (
        home == "truncated"
        and last["status"] == 200
        and last["truncated"]
        and (last["headers"].get("content-type", "").split(";")[0].lower() == "text/html")
    ):
        stage = "partial_html"
        config = replace(CONFIG, max_response_bytes=4_000_000)
    elif home == "DomainDeferred" and 0 < float(row.get("default_delay") or 0) <= 60:
        stage = "longer_wait"
    elif (
        row.get("rules") == "unrecognized"
        and not last["truncated"]
        and _looks_like_robots(last["text"], last["headers"].get("content-type", ""))
    ):
        stage = "text_policy"
    else:
        return None
    base = f"https://{host}/"
    if entry != base and recovery_url(base, entry) != entry:
        raise ValueError("entry outside sampled site")
    return dict(
        stage=stage,
        entry=entry,
        sources=candidate["sources"] if candidate else [last["url"]],
        max_hops=5,
        config=config,
    )


def plan():
    baseline, cohort = prior.inventory()
    if digest(PREVIOUS) != "87f4f24ca5b36bd90c5020b30a3bedb3370f9aa01615a6381fee7d5759446bf0":
        raise ValueError("changed recovery data")
    previous = {r["host"]: r for r in map(json.loads, PREVIOUS.read_text().splitlines())}
    if previous.keys() != cohort.keys():
        raise ValueError("incomplete first recovery")
    path = prior.first_wave.PLAN
    targets = json.loads(path.read_bytes())["targets"]
    history = {h: [r, *previous.get(h, {}).get("observations", [])] for h, r in baseline.items()}
    directories = dict(
        wikidata=[path.parent / name for name in ("role-wikidata.jsonl", "holdout-wikidata.jsonl")],
        universities=path.parent / "university-directory.json",
    )
    origins = site_frame.crux_roots(history, path.parent / "crux-202611", checksum=CRUX_CHECKSUM)
    candidates = site_frame.candidate_roots(targets, history, **directories)
    additional = site_frame.candidate_roots(targets, history, crux=origins, **directories)
    checks = wave_outcomes._dns_checks(OUT / "dns.jsonl", history)
    _, held = prior.first_wave.frame()
    jobs, extra = {}, {}
    for host, rows in history.items():
        if host in held or any(r.get("home", {}).get("result") == "html" for r in rows):
            continue
        directory = prior.OUT if host in previous else prior.first_wave.OUT
        with gzip.open(directory / (host + ".json.gz")) as stream:
            saved = json.load(stream)
        if host in previous:
            if saved["result"] != previous[host]:
                raise ValueError("recovery receipt differs from index")
            saved = saved["visits"][-1]
        if saved["host"] != rows[-1]["host"]:
            raise ValueError("mismatched visit")
        candidate = candidates.get(host) or additional.get(host)
        job = select(host, rows, saved["requests"][-1], candidate, address=checks.get(host))
        if job:
            group = extra if job["stage"] == "browser_origin" else jobs
            group[host] = job
    # First test one of each intervention, then resume without repeating them.
    first = {}
    for h, job in jobs.items():
        first.setdefault(job["stage"], h)
    queue = {h: jobs[h] for h in dict.fromkeys([*first.values(), *jobs])}
    queue.update(extra)
    manifest = [(h, j["stage"], j["entry"], j["sources"]) for h, j in queue.items()]
    if hashlib.sha256(json.dumps(manifest).encode()).hexdigest() != (
        "d08d766ae4f1bfc58dc181c120fc653d7145d31275aabc30cb96b5d5ed1db68d"
    ):
        raise ValueError("changed follow-up roster; review before dispatch")
    return targets, history, queue, origins


async def run(limit):
    targets, history, jobs, origins = plan()
    await collect(targets, history, jobs, origins, OUT, limit)


async def collect(targets, history, jobs, origins, directory, limit):
    print("Eligible:", dict(Counter(j["stage"] for j in jobs.values())), flush=True)
    baseline = {
        h: max(rows, key=lambda r: (recovery_report._html(r), recovery_report._known(r)))
        for h, rows in history.items()
    }

    def report(results):
        recovery_report.publish(baseline, results, directory, len(jobs))
        wave_outcomes.publish(
            targets, history, results, directory, origins=origins, dns_path=OUT / "dns.jsonl"
        )

    await prior.collect(jobs, directory, limit, report)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--through", type=int, choices=(0, 5, 49, 88), default=0)
    args = parser.parse_args()
    os.umask(0o077)
    OUT.mkdir(mode=0o700, exist_ok=True)
    with (prior.first_wave.OUT / ".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        asyncio.run(run(args.through))
