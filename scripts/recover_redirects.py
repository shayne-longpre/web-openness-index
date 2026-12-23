"""Bounded recovery for the reviewed study. The original redirect pass allows one hop."""

import argparse
import asyncio
import fcntl
import gzip
import json
import os
import subprocess
import sys
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlsplit

import httpx

from web_openness.client import BROWSER_POLICIES, SiteClient
from web_openness.domain_labels import load_labels
from web_openness.governance import CeaseList
from web_openness.probes import HomepageProbe, RobotsProbe
from web_openness.probes.base import ProbeContext
from web_openness.probes.provider_signals import challenge_actions
from web_openness.probes.robots import policy_allows
from web_openness.redirects import recovery_url
from web_openness.site_catalog import digest

if __package__:
    from . import first_wave, replay_static_pilot, wave_report
    from . import static_pilot as pilot
    from .page_quality import source_quality
    from .pilot_state import load_results, restore_pacing
else:
    import first_wave
    import replay_static_pilot
    import static_pilot as pilot
    import wave_report
    from page_quality import source_quality
    from pilot_state import load_results, restore_pacing

CONFIG = replace(first_wave.CONFIG, request_budget=4)
OUT = first_wave.OUT.parent / "wave-1-redirects"
BASE = first_wave.OUT / "results.jsonl"
CANARY = ("unl.edu", "nist.gov", "wikipedia.org", "clever.com", "zoom.us")


def target(result):
    if (
        result.status_code in {301, 302, 303, 307, 308}
        and (result.error or "").startswith("TooManyRedirects:")
        and not result.truncated
        and challenge_actions(result) == []
    ):
        return result.safe_redirect
    return None


def _route(url):
    """The policy check, request and replay must all see the exact same path and query."""
    parts = urlsplit(url)
    return parts.path + ("?" + parts.query if parts.query else "")


def paused():
    return any(
        (folder / "STOP").exists()
        for folder in (
            OUT,
            first_wave.OUT,
            first_wave.OUT.parent / "wave-1-followup",
            first_wave.OUT.parent / "wave-1-review",
        )
    )


def redirect_candidates(targets, matrix):
    """Reinspect only redacted redirects our wider public-path policy could resolve."""
    if __package__:
        from . import pilot_sources
    else:
        import pilot_sources
    previous = pilot_sources.prior_visits(targets)
    cease = CeaseList.load(pilot.CEASE)
    candidates = {}
    for target_row, row in zip(targets, matrix, strict=True):
        host = target_row["host"]
        if host != row["sample"] or row["review"] != target_row["review_status"]:
            raise ValueError("redirect inventory does not match panel")
        if row["review"] not in {"eligible", "prior_sample"} or not (
            row["outcome"] == "redirect" or row.get("rules_gap") == "rules_redirect"
        ):
            continue
        visit = pilot_sources.primary(target_row) or previous.get(host)
        if not visit or visit["host"] != host or not visit["requests"]:
            continue
        last = visit["requests"][-1]
        reason = last.get("redirect_stop", "legacy")
        if (
            reason in {"unapproved_path_or_form", "alternate_rules_path", "legacy"}
            and not last.get("safe_redirect")
            and not last["truncated"]
            and last["status"] in {301, 302, 303, 307, 308}
            and last.get("error") == "TooManyRedirects"
            and not any(r["status"] == 429 for r in visit["requests"])
            and challenge_actions(
                SimpleNamespace(headers=last["headers"], status_code=last["status"])
            )
            == []
            and not cease.blocks(host)
        ):
            candidates[host] = reason
    return candidates


def inventory():
    hosts, held = first_wave.frame()
    if digest(BASE) != "7570090d1d750af1b5485f36d7327ca64a1b9584911446936e4794bae317bfa6":
        raise ValueError("changed first-wave results; review before recovery")
    rows = {r["host"]: r for line in BASE.read_text().splitlines() if (r := json.loads(line))}
    if set(rows) != set(hosts):
        raise ValueError("unexpected study sample")
    candidates = {}
    for host, row in rows.items():
        if host in held:
            continue
        if row.get("rules") == "redirect":
            stage = "rules"
        elif row.get("home", {}).get("result") == "redirect":
            stage = "home"
        else:
            continue
        root = f"https://{host}/"
        if not recovery_url(root, f"https://www.{host}/"):
            continue  # Not a registrable apex with an own www.
        with gzip.open(first_wave.OUT / (host + ".json.gz")) as stream:
            original = json.load(stream)
        last = original["requests"][-1]
        if (
            original["host"] != host
            or last["url"] != root + ("robots.txt" if stage == "rules" else "")
            or last["status"] != row["status"][-1]
        ):
            raise ValueError("inconsistent original visit")
        if (
            last["error"] == "TooManyRedirects"
            and not last["truncated"]
            and challenge_actions(
                SimpleNamespace(headers=last["headers"], status_code=last["status"])
            )
            == []
        ):
            candidates[host] = stage
    if len(candidates) != 443 or not set(CANARY).issubset(candidates):
        raise ValueError("redirect cohort changed")
    return rows, {h: candidates[h] for h in dict.fromkeys([*CANARY, *candidates])}


async def recover(
    host,
    stage,
    pace,
    *,
    transport_factory=first_wave.WaveTransport,
    captures=None,
    entry=None,
    max_hops=1,
    config=None,
    expanded_redirects=False,
):
    config = config or CONFIG
    if expanded_redirects and (config.max_redirects or config.transient_retry_limit):
        raise ValueError("manual redirect control requires automatic hops and retries disabled")
    root = f"https://{host}/"
    entry = entry or root
    if (entry != root and recovery_url(root, entry, expanded=expanded_redirects) != entry) or not (
        0 <= max_hops <= 5
    ):
        raise ValueError("unreviewed entry or hop limit")
    result = dict(
        host=host, stage=stage, end="interrupted", dispatch=[], status=[], observations=[]
    )
    current = urlsplit(entry).hostname
    next_host = 0.0
    path = _route(entry)
    seen = set()
    hops = 0
    while True:
        origin = "https://" + current
        rules = origin + "/robots.txt"

        def available(name=current):
            return (
                not paused()
                and not (pace.directory / "STOP").exists()
                and not CeaseList.load(pilot.CEASE).blocks(name)
            )

        if not available():
            result["end"] = (
                "interrupted" if paused() or (pace.directory / "STOP").exists() else "opt_out"
            )
            break
        transport = transport_factory(pace)
        transport.next_host = next_host
        visit = {"host": current, "requests": [], "end": "rules_unknown"}
        if captures is not None:
            captures.append(visit)
        destination = stop = None
        try:
            async with (
                asyncio.timeout(max(210, config.domain_timeout_seconds)),
                SiteClient(
                    config,
                    transport=transport,
                    expanded_redirects=expanded_redirects,
                    browser_policies=stage == "paired",
                ) as client,
            ):
                ctx = ProbeContext(current, origin, config, client, target_url=origin + path)

                policy_url = rules
                rules_urls = {rules}

                def allowed(url, ctx=ctx, available=available, rules_urls=rules_urls):
                    return available() and (
                        (url in rules_urls and url not in seen)
                        or (url == ctx.page_url and policy_allows(ctx, url))
                    )

                client.request_allowed = allowed
                response = await client.get(rules)
                # A same-origin /robots.txt redirect is still a rules request,
                # never permission to treat its target as the homepage.
                while expanded_redirects and (alias := target(response)):
                    if urlsplit(alias).hostname != current:
                        break
                    if alias in seen or alias == policy_url:
                        stop = "loop"
                    elif hops >= max_hops:
                        stop = "hop_limit"
                    elif len(seen) + 1 >= config.request_budget:
                        stop = "budget"
                    if stop:
                        break
                    visit.setdefault("rules_redirects", []).append(pilot.receipt(response))
                    seen.add(policy_url)
                    hops += 1
                    policy_url = alias
                    rules_urls.add(policy_url)
                    response = await client.get(policy_url)
                if policy_url != rules:
                    seen.add(policy_url)
                    response = replace(response, requested_url=rules)
                await RobotsProbe().interpret(ctx, response)
                while True:
                    visit["requests"].append(pilot.receipt(response))
                    if stage == "paired":
                        # Apply the site's policy in memory, never save nonces in raw receipts.
                        for header in BROWSER_POLICIES:
                            if header in response.headers:
                                visit["requests"][-1]["headers"][header] = response.headers[header]
                    if response.requested_url == rules and policy_url != rules:
                        visit["requests"][-1]["final_url"] = policy_url
                    seen.add(response.requested_url)
                    if stop:
                        break
                    destination = target(response)
                    if destination:
                        parts = urlsplit(destination)
                        if response.requested_url == rules and path != "/":
                            stop = "landing_policy_redirect"
                        elif destination in seen or (
                            parts.hostname != current
                            and f"https://{parts.hostname}/robots.txt" in seen
                        ):
                            stop = "loop"
                        elif hops >= max_hops:
                            stop = "hop_limit"
                        elif len(seen) >= config.request_budget:
                            stop = "budget"
                        if stop:
                            destination = None
                            break
                        hops += 1
                        if parts.hostname != current:
                            break
                        ctx.target_url = destination
                        destination = None
                    elif response.requested_url != rules or "robots_policy" not in ctx.shared:
                        stop = response.redirect_stop
                        if response.status_code in {301, 302, 303, 307, 308}:
                            if challenge_actions(response) != []:
                                stop = "challenge_or_ambiguous"
                            elif response.truncated:
                                stop = "truncated_redirect"
                        break
                    if not policy_allows(ctx, ctx.page_url):
                        visit["end"] = "landing_excluded" if visit["end"] == "home" else "excluded"
                        visit["denied_url"] = ctx.page_url
                        break
                    if len(seen) >= config.request_budget:
                        stop = "budget"
                        break
                    await HomepageProbe().collect(ctx)
                    response = ctx.shared["homepage_response"]
                    path = _route(ctx.page_url)
                    visit["end"] = "home"
        except (pilot.PilotStopped, TimeoutError):
            visit["end"] = "interrupted"
            destination = None
        except (UnicodeError, httpx.HTTPError, httpx.InvalidURL, RecursionError) as exc:
            # A malformed response must not cancel other sites. Infrastructure
            # failures (disk, database, programming errors) still stop the run.
            result.update(end="error", error=type(exc).__name__)
            break
        finally:
            result["dispatch"].extend(transport.dispatch)
            result["status"].extend(r["status"] for r in visit.get("rules_redirects", []))
            result["status"].extend(r["status"] for r in visit["requests"])
            next_host = transport.next_host
        records = visit["requests"]
        if len(records) > 2:
            records = [records[0], records[-1]]
        try:
            obs = await replay_static_pilot.analyze(
                {**visit, "requests": records},
                # Paired visits discard the legacy site label. A separate
                # directory classifier must not prevent browser observation.
                classify=stage
                not in {"paired", "redirect_recheck", "interruption_recovery", "delay_recovery"},
                include_partial_head=True,
                expanded_redirects=expanded_redirects,
                landing=path if path != "/" and len(records) > 1 else None,
            )
            if obs.get("home", {}).get("result") == "html":
                obs["home"]["quality"] = source_quality(response)
        except Exception as exc:
            result.update(end="replay_error", error=type(exc).__name__)
            break
        if stop:
            obs["redirect_stop"] = stop
        if "denied_url" in visit:
            obs["denied_url"] = visit["denied_url"]
        result["observations"].append(obs)
        result["end"] = visit["end"]
        if not destination:
            break
        parts = urlsplit(destination)
        current = parts.hostname
        path = "/" if parts.path == "/robots.txt" else _route(destination)
    return result


class RecoveryPace(pilot.Pace):
    async def wait(self):
        await super().wait()
        if paused():
            raise pilot.PilotStopped


async def run(limit):
    if __package__:
        from .recovery_report import publish
    else:
        from recovery_report import publish

    baseline, cohort = inventory()
    await collect(
        {h: {"stage": stage} for h, stage in cohort.items()},
        OUT,
        limit,
        lambda results: publish(baseline, results, OUT, len(cohort)),
    )


async def collect(cohort, directory, limit, report, *, labels=None, checks=None, retired=()):
    """Claim each host once; enforce the same controls across recovery passes."""
    if labels is None:
        labels = load_labels(first_wave.LABELS)
    results = load_results(cohort, directory)
    if not limit:
        report(results)
        return
    # An explicitly reviewed interruption stays visible in the report but is
    # neither a successful canary nor eligible to be tried a second time.
    if any(results.get(h, {}).get("end") != "interrupted" for h in retired):
        raise ValueError("missing or changed interrupted claim")
    cohort = {h: job for h, job in cohort.items() if h not in retired}
    if checks:
        checks(cohort, results, limit)
    if limit > 5 and any(
        h not in results or results[h]["end"] in {"interrupted", "replay_error", "error"}
        for h in list(cohort)[:5]
    ):
        raise SystemExit("Check five canary visits first.")
    stop = directory / "STOP"
    if limit and (paused() or stop.exists()):
        raise SystemExit("STOP set; review before resuming.")
    pace = RecoveryPace(directory, interval=2.75)
    slots = asyncio.Semaphore(3)
    failures = restore_pacing(pace, results)

    async def one(host, job):
        nonlocal failures
        async with slots:
            if host in results or paused() or stop.exists() or pace.limits >= 2:
                return
            path = directory / (host + ".json.gz")
            # Exclusive claim: an interrupted visit cannot be silently retried.
            with path.open("xb") as stream:
                captures = []
                options = {k: v for k, v in job.items() if k != "sources"}
                result = await recover(host, pace=pace, captures=captures, **options)
                if "entry" in job:
                    result.update(entry=job["entry"], sources=job.get("sources", []))
                for obs in result["observations"]:
                    home = obs.get("home", {})
                    if home.get("result") == "html":
                        obs["label_check"] = wave_report.compare(
                            home.get("classification"), labels.get(host)
                        )
                payload = {"result": result, "visits": captures}
                stream.write(gzip.compress(json.dumps(payload).encode(), mtime=0))
            results[host] = result
            if result["end"] != "opt_out":
                failures = 0 if any(result["status"]) else failures + 1
            if failures >= 10 or pace.limits >= 2:
                stop.touch()
            print(len(results), result["status"], result["end"], flush=True)
            if len(results) % 5 == 0:
                report(results)

    try:
        async with asyncio.TaskGroup() as tasks:
            for host, job in list(cohort.items())[:limit]:
                tasks.create_task(one(host, job))
    finally:
        report(results)
    if paused() or stop.exists():
        raise SystemExit("Recovery paused; inspect the last receipts before continuing.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--through", type=int, required=True, choices=(5, 25, 443))
    parser.add_argument("--background", action="store_true")
    args = parser.parse_args()
    os.umask(0o077)
    OUT.mkdir(mode=0o700, exist_ok=True)
    if args.background:
        with (OUT / "collection.log").open("a") as log:
            child = subprocess.Popen(
                [sys.executable, str(Path(__file__).resolve()), "--through", str(args.through)],
                cwd=first_wave.ROOT,
                start_new_session=True,
                stdin=subprocess.DEVNULL,
                stdout=log,
                stderr=subprocess.STDOUT,
            )
        print(f"Started PID {child.pid}; check {OUT / 'collection.log'}")
        sys.exit()
    with (first_wave.OUT / ".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        asyncio.run(run(args.through))
