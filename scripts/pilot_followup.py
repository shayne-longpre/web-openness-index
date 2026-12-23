"""One selected work, one advertised API description and public DNS. Offline by default."""

import argparse
import asyncio
import fcntl
import gzip
import json
import os
from collections import Counter
from contextlib import asynccontextmanager
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from urllib.parse import urlsplit

from web_openness.client import SiteClient
from web_openness.domains import registrable_domain
from web_openness.governance import CeaseList
from web_openness.page_selection import select_pages
from web_openness.probes import HomepageProbe, MetadataProbe, RobotsProbe
from web_openness.probes.base import ProbeContext
from web_openness.probes.dns_metadata import DNSMetadataProbe
from web_openness.probes.openapi import OpenAPIProbe
from web_openness.probes.robots import policy_allows

if __package__:
    from . import crux_pilot as crux
    from . import recover_redirects as runner
    from .page_quality import is_interstitial
    from .pilot_sources import primary
    from .replay_static_pilot import SavedVisit, disposition
else:
    import crux_pilot as crux
    import recover_redirects as runner
    from page_quality import is_interstitial
    from pilot_sources import primary
    from replay_static_pilot import SavedVisit, disposition

OUT = crux.OUT / "followup"
CONFIG = replace(crux.CONFIG, request_budget=3)


def _same_origin(url, host):
    p = urlsplit(url)
    return (
        p.scheme == "https"
        and p.netloc == host
        and p.path not in {"", "/", "/robots.txt"}
        and not (p.query or p.fragment or "\\" in url)
    )


def candidates(ctx, *, version=1):
    """Select before evaluating policy. Never substitute a more accessible page."""
    home = ctx.shared.get("homepage_response")
    job = dict(host=ctx.domain, home=ctx.page_url, work=None, permitted=False, api=None)
    if not (
        home
        and disposition(home) == "html"
        and home.requested_url == ctx.page_url
        and policy_allows(ctx, ctx.page_url)
        and not is_interstitial(home.text)
    ):
        return job
    selection = select_pages(
        ctx.page_url, home.text, seed="page-v1", version=version, robots_tags=home.robots_tags
    )
    job["selection"] = selection.status
    if version >= 2:
        job.update(tier=selection.tier, eligible=selection.eligible)
    if version == 3:
        job["kind"] = selection.kinds[0] if selection.urls else None
    if selection.urls:
        job["work"] = work = selection.urls[0]
        job["permitted"] = _same_origin(work, ctx.domain) and policy_allows(ctx, work)
    # An unusable page could contain a nofollow directive we failed to inspect.
    if selection.status not in {"selected", "no_candidates"}:
        return job
    for url in ctx.shared.get("openapi_candidates") or ():
        if (
            _same_origin(url, ctx.domain)
            and url not in {ctx.page_url, job["work"]}
            and url.lower().endswith(".json")
            and policy_allows(ctx, url)
        ):
            job["api"] = url
            break
    return job


async def plan():
    """Only HTTP after a complete approved visit. DNS never visits the gateway."""
    rows, cohort = crux.plan()
    targets = {t["host"]: t for t in rows}
    jobs = {}
    for host in cohort:
        visit = primary(targets[host])
        if not visit or visit["end"] in {"interrupted", "opt_out", "error", "replay_error"}:
            continue
        requests = visit["requests"]
        if not requests or any(r["status"] == 429 for r in requests):
            continue
        job = dict(host=host, home=None, work=None, permitted=False, api=None)
        if visit["end"] == "home" and len(requests) == 2 and requests[-1]["status"] == 200:
            name = visit["host"]
            rules, home = requests
            ctx = ProbeContext(
                name, "https://" + name, CONFIG, SavedVisit(requests), target_url=home["url"]
            )
            await RobotsProbe().collect(ctx)
            await HomepageProbe().collect(ctx)
            if (page := ctx.shared.get("homepage_response")) and disposition(page) == "html":
                await MetadataProbe().collect(ctx)
                job = candidates(ctx)
                if job["permitted"] or job["api"]:
                    job["policy"] = rules
        jobs[host] = job
    return dict(sorted(jobs.items(), key=lambda item: not (item[1]["permitted"] or item[1]["api"])))


def load_results():
    _, cohort = crux.plan()
    return runner.load_results({h: {"stage": "followup"} for h in cohort}, OUT)


def _available(sample, name):
    cease = CeaseList.load(runner.pilot.CEASE)
    return not any(cease.blocks(h) for h in {sample, name, "tollbit." + registrable_domain(name)})


def _paused():
    folders = (OUT, crux.OUT, crux.OUT.parent / "crux-indicators")
    return runner.paused() or any((d / "STOP").exists() for d in folders)


class FollowupPace(runner.RecoveryPace):
    async def wait(self):
        await super().wait()
        if _paused():
            raise runner.pilot.PilotStopped


@asynccontextmanager
async def allowed_client(row, job, transport, targets, *, config=CONFIG, refresh_stale=True):
    """Recheck fresh rules from verified bytes; fetch stale rules before any new page."""
    name = job["host"]
    origin = "https://" + name
    rules = origin + "/robots.txt"
    policy = job["policy"]
    age = datetime.now(UTC) - datetime.fromisoformat(policy["at"])
    root = registrable_domain(row["host"])
    if (
        age < timedelta()
        or policy["url"] != rules
        or name not in {root, "www." + root}
        or not job["home"].startswith(origin + "/")
        or config.max_redirects
        or config.transient_retry_limit
    ):
        raise ValueError("invalid policy receipt")
    refresh = age >= timedelta(days=1)
    if refresh and not refresh_stale:
        yield None
        return
    ctx = ProbeContext(name, origin, config, SavedVisit([policy]), target_url=job["home"])
    if not refresh:
        await RobotsProbe().collect(ctx)
        cached = ctx.shared.get("robots_policy")
        if cached is None:
            yield None
            return
        delay = cached.crawl_delay(config.user_agent_token) or 0
        config = replace(config, request_delay_seconds=max(config.request_delay_seconds, delay))
    targets = frozenset(targets) - {ctx.page_url, rules}

    def allowed(url):
        if _paused() or not _available(row["host"], name):
            return False
        if url == rules:
            return refresh and not ctx.client.records
        return url in targets and _same_origin(url, name) and policy_allows(ctx, url)

    async with SiteClient(config, transport=transport, request_allowed=allowed) as client:
        ctx.client = client
        if refresh:
            await RobotsProbe().collect(ctx)
            row["rules"] = runner.pilot.receipt(ctx.shared["robots_response"])
        yield ctx if policy_allows(ctx, ctx.page_url) else None


async def _http(row, job, transport, *, config=CONFIG):
    targets = {job["work"] if job["permitted"] else None, job["api"]} - {None}
    async with allowed_client(row, job, transport, targets, config=config) as ctx:
        if ctx is None:
            return "rules_unavailable_or_excluded"
        if job["permitted"] and ctx.client.request_allowed(job["work"]):
            result = await ctx.client.get(job["work"])
            row["work"] = runner.pilot.receipt(result)
            if disposition(result) != "html" or is_interstitial(result.text):
                return "work_stopped"
        if job["api"] and ctx.client.request_allowed(job["api"]):
            ctx.shared["openapi_candidates"] = [job["api"]]
            findings = await OpenAPIProbe().collect(ctx)
            row["api"] = {k: v.model_dump(mode="json") for k, v in findings.items()}
        return "complete" if row["work"] or row["api"] else "excluded"


async def visit(host, job, pace, dns_pace):
    """Never change a denied/failed homepage into an HTTP job. DNS stands on its own."""
    row = dict(
        host=host,
        stage="followup",
        end="opt_out",
        status=[],
        dispatch=[],
        work=None,
        rules=None,
        api={},
        dns=None,
    )
    name = job["host"]
    try:
        await dns_pace.wait()
        if _paused() or pace.limits >= 2:
            raise runner.pilot.PilotStopped
        if not _available(host, name):
            return row
        ctx = ProbeContext(name, "https://" + name, CONFIG, SavedVisit([]))
        dns = (await DNSMetadataProbe().collect(ctx))["agent.tollbit_gateway"]
        row["dns"] = dns.model_dump(mode="json")
        row["end"] = "dns"
        if job["permitted"] or job["api"]:
            transport = runner.first_wave.WaveTransport(pace)
            try:
                async with asyncio.timeout(240):
                    row["end"] = await _http(row, job, transport)
            finally:
                row["dispatch"] = transport.dispatch
                row["status"] = [r["status"] for r in (row["rules"], row["work"]) if r]
                if row["api"]:
                    evidence = row["api"]["agent.openapi"]["evidence"]
                    row["status"].extend(e["http_status"] for e in evidence)
    except (runner.pilot.PilotStopped, TimeoutError):
        row["end"] = "interrupted"
    return row


async def collect(limit):
    jobs, results = await plan(), load_results()
    print(
        dict(
            domains=len(jobs),
            selected=sum(bool(j["work"]) for j in jobs.values()),
            permitted=sum(j["permitted"] for j in jobs.values()),
            api=sum(bool(j["api"]) for j in jobs.values()),
            recorded=len(results),
        ),
        flush=True,
    )
    if not limit:
        return
    for n in (5, 25):
        if limit > n:
            batch = [results.get(h) for h in list(jobs)[:n]]
            if (
                any(not r or r["end"] == "interrupted" or 429 in r["status"] for r in batch)
                or sum(any(r["status"]) for r in batch) < n * 0.8
                or sum(bool(r.get("dns") and r["dns"]["outcome"] != "error") for r in batch)
                < n * 0.8
            ):
                raise SystemExit(f"Review {n} canaries first.")
    OUT.mkdir(mode=0o700, exist_ok=True)
    pace = FollowupPace(OUT, interval=2.75)
    dns_pace = runner.pilot.Pace(OUT, interval=0.4)
    web, dns_only = asyncio.Semaphore(2), asyncio.Semaphore(1)
    errors = Counter()
    errors["http"] = runner.restore_pacing(
        pace, {h: r for h, r in results.items() if r["status"] or r["dispatch"]}
    )

    async def one(host, job):
        async with web if (job["permitted"] or job["api"]) else dns_only:
            if host in results or _paused() or pace.limits >= 2:
                return
            with (OUT / (host + ".json.gz")).open("xb") as stream:
                row = await visit(host, job, pace, dns_pace)
                stream.write(gzip.compress(json.dumps({"result": row}).encode(), mtime=0))
            results[host] = row
            if row["dns"]:
                errors["dns"] = errors["dns"] + 1 if row["dns"]["outcome"] == "error" else 0
            if row["dispatch"] or row["status"]:
                errors["http"] = errors["http"] + 1 if not any(row["status"]) else 0
            if max(errors.values()) >= 10 or pace.limits >= 2:
                (OUT / "STOP").touch()
            if len(results) % 5 == 0:
                print(len(results), Counter(r["end"] for r in results.values()), flush=True)

    async with asyncio.TaskGroup() as group:
        for host, job in list(jobs.items())[:limit]:
            group.create_task(one(host, job))
    if _paused():
        raise SystemExit("Pilot paused; review saved receipts first.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--through", type=int, choices=(0, 5, 25, 1000), default=0)
    args = parser.parse_args()
    os.umask(0o077)
    with (runner.first_wave.OUT / ".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        asyncio.run(collect(args.through))
