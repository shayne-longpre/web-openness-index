"""One bounded revisit for the reviewed public-site gaps. No arguments = offline."""

import argparse
import asyncio
import fcntl
import gzip
import hashlib
import json
import os
from dataclasses import replace
from types import SimpleNamespace
from urllib.parse import urlsplit

from web_openness.probes.provider_signals import challenge_actions
from web_openness.probes.robots import parse_robots
from web_openness.redirects import recovery_url
from web_openness.site_catalog import digest

if __package__:
    from . import wave_followup as wave
else:
    import wave_followup as wave

OUT = wave.OUT.parent / "wave-1-review"
FIRST = wave.prior.first_wave
PREVIOUS = wave.OUT / "recovered.jsonl"
EXTRA = FIRST.PLAN.parent / "wave-1-extra-origins.json"
CANARY = ("wikipedia.org", "intel.com", "arte.tv", "spotify.com", "latimes.com")
WAIT = replace(
    wave.CONFIG, max_politeness_wait_seconds=605, domain_timeout_seconds=700, request_budget=2
)
RESTRICTED = {401, 402, 403, 407, 429, 451}


def select(host, history, receipt, *, recent, candidate, dns):
    """Require an actionable reason, not just a missing page."""
    if (
        receipt["status"] in RESTRICTED
        or receipt.get("redirect_stop")
        or any(
            row["end"] not in {"home", "rules_unknown"}
            or row.get("redirect_stop")
            or RESTRICTED.intersection(row.get("status", ()))
            or row.get("rules") in {"other_http", "challenge_or_ambiguous", "unrecognized"}
            or row.get("home", {}).get("result") in {"html", "other_http", "challenge_or_ambiguous"}
            for row in history
        )
    ):
        return None
    last = history[-1]
    home = last.get("home", {}).get("result")
    result = home or last["rules"]
    root = "https://" + last["host"] + "/"
    entry = root + (last.get("landing", "/")[1:] if home else "")
    if receipt["status"] != last["status"][-1] or receipt["url"] != (
        entry if home else root + "robots.txt"
    ):
        raise ValueError("receipt and previous outcome disagree")
    if (
        challenge_actions(
            SimpleNamespace(headers=receipt["headers"], status_code=receipt["status"])
        )
        != []
    ):
        return None
    if dns not in {None, "DNSNoAddress", "DNSTimeout"} or (
        result == "URLSafetyError" and dns is None
    ):
        return None
    config = wave.CONFIG
    sources = [receipt["url"]]
    if result == "redirect" and (
        receipt["status"] not in {301, 302, 303, 307, 308}
        or receipt["error"] != "TooManyRedirects"
        or receipt["truncated"]
    ):
        return None
    if (
        candidate
        and not recent
        and dns in {None, "DNSNoAddress"}
        and result
        in {"redirect", "ConnectTimeout", "ReadTimeout", "ConnectError", "URLSafetyError"}
        and candidate["url"] == f"https://www.{host}/"
        and all(row["host"] == host for row in history)
    ):
        stage, entry, sources = "documented_root", candidate["url"], candidate["sources"]
    elif result == "redirect" and not recent:
        stage = "page_redirect" if home else "rules_redirect"
    elif result == "DomainDeferred" and 0 < float(last.get("default_delay") or 0) <= 600:
        stage, config = "respect_delay", WAIT
    elif (
        home == "truncated"
        and receipt["status"] == 200
        and receipt["truncated"]
        and (receipt["headers"].get("content-type", "").split(";")[0].lower() == "text/html")
    ):
        stage, config = "large_page", replace(config, max_response_bytes=6_000_000)
    elif not recent and (
        result in {"ConnectTimeout", "ReadTimeout", "RemoteProtocolError"}
        or (result == "URLSafetyError" and dns == "DNSTimeout")
    ):
        stage, config = "timeout_or_protocol", replace(config, timeout_seconds=18)
    else:
        return None
    base = f"https://{host}/"
    if entry != base and recovery_url(base, entry) != entry:
        raise ValueError("unreviewed address")
    # A second ten-minute wait would exceed the visit deadline. Record the redirect instead.
    return dict(
        stage=stage,
        entry=entry,
        sources=sources,
        max_hops=0 if stage == "respect_delay" else 5,
        config=config,
    )


def plan():
    targets, history, _, origins = wave.plan()
    if digest(EXTRA) != "4390fd47ed0d210eea94d0224eae702451a0ee22ba16c732583555843e096e37":
        raise ValueError("changed supplementary origin list")
    if digest(PREVIOUS) != "66f260a3778dcaaf19370e8b85d74988c556e8a5edce2b75f83446dcc5fea8d7":
        raise ValueError("changed follow-up observations")
    latest = {r["host"]: r for r in map(json.loads, PREVIOUS.read_text().splitlines())}
    for host, row in latest.items():
        history[host].extend(row["observations"])
    extra = json.loads(EXTRA.read_bytes())
    all_origins = {host: origins.get(host, {}) | extra.get(host, {}) for host in history}
    candidates = wave.site_frame.candidate_roots(
        targets,
        history,
        crux=all_origins,
        wikidata=[
            EXTRA.parent / name for name in ("role-wikidata.jsonl", "holdout-wikidata.jsonl")
        ],
        universities=EXTRA.parent / "university-directory.json",
    )
    checks = wave.wave_outcomes._dns_checks(wave.OUT / "dns.jsonl", history)
    _, held = FIRST.frame()
    jobs = {}
    for target in targets:
        host = target["host"]
        if host in held or target.get("review", {}).get("candidate_kind") != "site":
            continue
        rows = history[host]
        if wave.site_frame.evidence(rows)[1]:
            continue
        directory = wave.OUT if host in latest else wave.prior.OUT if len(rows) > 1 else FIRST.OUT
        with gzip.open(directory / (host + ".json.gz")) as stream:
            saved = json.load(stream)
        visit = saved.get("visits", [saved])[-1]
        if visit["host"] != rows[-1]["host"]:
            raise ValueError("mismatched prior hostname")
        last = visit["requests"][-1]
        if (
            last["status"] in {301, 302, 303, 307, 308}
            and not last["error"]
            and not last.get("safe_redirect")
            and not rows[-1].get("redirect_stop")
        ):
            rows[-1]["redirect_stop"] = "no_followable_location"
        www = f"www.{host}"
        if (
            rows[-1].get("home", {}).get("result") in {"redirect", "ConnectTimeout"}
            and all(r["host"] == host for r in rows)
            and f"https://{www}/" in all_origins[host]
            and rows[-1]["rules"] == "parsed"
            and any(
                urlsplit(u).netloc == www and u.startswith("https://")
                for u in parse_robots(visit["requests"][0]["text"]).sitemaps
            )
        ):
            candidates[host] = {"url": f"https://{www}/", "sources": ["crux", "sitemap"]}
        job = select(
            host,
            rows,
            last,
            recent=host in latest,
            candidate=candidates.get(host),
            dns=checks.get(host),
        )
        if job:
            jobs[host] = job
    waiting = [host for host, job in jobs.items() if job["stage"] == "respect_delay"]
    order = dict.fromkeys([*CANARY, *waiting, *jobs])
    manifest = [(h, jobs[h]["entry"], jobs[h]["stage"]) for h in order]
    if hashlib.sha256(json.dumps(manifest).encode()).hexdigest() != (
        "a45e55645191634bb37b6c123612b7fbe249e6354aa1c1229c0642bbf062b7ec"
    ):
        raise ValueError("review new targets before dispatch")
    return targets, history, {h: jobs[h] for h in order}, origins


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--through", type=int, choices=(0, 5, 112), default=0)
    args = parser.parse_args()
    os.umask(0o077)
    OUT.mkdir(mode=0o700, exist_ok=True)
    with (FIRST.OUT / ".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        asyncio.run(wave.collect(*plan(), OUT, args.through))
