"""One follow-up on confirmed first-wave redirects, never a general-purpose URL list."""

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

from web_openness.client import SiteClient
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
else:
    import first_wave
    import replay_static_pilot
    import static_pilot as pilot
    import wave_report

CONFIG = replace(first_wave.CONFIG, request_budget=3)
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


def paused():
    return (OUT / "STOP").exists() or (first_wave.OUT / "STOP").exists()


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


async def recover(host, stage, pace, *, transport_factory=first_wave.WaveTransport, captures=None):
    result = dict(
        host=host, stage=stage, end="interrupted", dispatch=[], status=[], observations=[]
    )
    current = host
    next_host = 0.0
    path = "/"
    for hop in range(2):
        origin = "https://" + current
        rules = origin + "/robots.txt"

        def available(name=current):
            return not paused() and not CeaseList.load(pilot.CEASE).blocks(name)

        if not available():
            result["end"] = "interrupted" if paused() else "opt_out"
            break
        transport = transport_factory(pace)
        transport.next_host = next_host
        visit = {"host": current, "requests": [], "end": "rules_unknown"}
        if captures is not None:
            captures.append(visit)
        try:
            async with asyncio.timeout(120), SiteClient(CONFIG, transport=transport) as client:
                ctx = ProbeContext(current, origin, CONFIG, client, target_url=origin + path)

                def allowed(url, ctx=ctx, rules=rules, available=available):
                    return available() and (
                        (url == rules and not ctx.client.records)
                        or (url == ctx.page_url and policy_allows(ctx, url))
                    )

                client.request_allowed = allowed
                await RobotsProbe().collect(ctx)
                response = ctx.shared["robots_response"]
                visit["requests"].append(pilot.receipt(response))
                destination = target(response)
                if policy_allows(ctx, ctx.page_url):
                    await HomepageProbe().collect(ctx)
                    response = ctx.shared["homepage_response"]
                    visit["requests"].append(pilot.receipt(response))
                    visit["end"] = "home"
                    destination = target(response)
                    if not hop and destination and urlsplit(destination).hostname == current:
                        ctx.target_url = destination
                        destination = None
                        if policy_allows(ctx, ctx.page_url):
                            await HomepageProbe().collect(ctx)
                            response = ctx.shared["homepage_response"]
                            visit["requests"].append(pilot.receipt(response))
                            path = urlsplit(ctx.page_url).path
                        else:
                            visit["end"] = "landing_excluded"
                elif "robots_policy" in ctx.shared:
                    visit["end"] = "excluded"
        except (pilot.PilotStopped, TimeoutError):
            visit["end"] = "interrupted"
            destination = None
        finally:
            result["dispatch"].extend(transport.dispatch)
            result["status"].extend(r["status"] for r in visit["requests"])
            next_host = transport.next_host
        records = visit["requests"]
        if len(records) == 3:
            records = [records[0], records[2]]
        try:
            obs = await replay_static_pilot.analyze(
                {**visit, "requests": records},
                classify=True,
                landing=path if path != "/" and len(records) > 1 else None,
            )
        except Exception as exc:
            result.update(end="replay_error", error=type(exc).__name__)
            break
        result["observations"].append(obs)
        result["end"] = visit["end"]
        if not destination or hop:
            break
        parts = urlsplit(destination)
        current = parts.hostname
        path = "/" if parts.path == "/robots.txt" else parts.path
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
    labels = load_labels(first_wave.LABELS)
    results = {}
    for path in OUT.glob("*.json.gz"):
        with gzip.open(path) as stream:
            saved = json.load(stream)["result"]
        host = saved["host"]
        if cohort.get(host) != saved["stage"] or path.name != host + ".json.gz":
            raise ValueError("unexpected recovery receipt")
        results[host] = saved
    if limit > 5 and not set(CANARY).issubset(results):
        raise SystemExit("Check five canary visits first.")
    if paused():
        raise SystemExit("STOP set; review before resuming.")
    pace = RecoveryPace(OUT, interval=2.75)
    slots = asyncio.Semaphore(3)
    failures = 0

    async def one(host, stage):
        nonlocal failures
        async with slots:
            if host in results or paused() or pace.limits >= 2:
                return
            path = OUT / (host + ".json.gz")
            # Exclusive claim: an interrupted visit cannot be silently retried.
            with path.open("xb") as stream:
                captures = []
                result = await recover(host, stage, pace, captures=captures)
                for obs in result["observations"]:
                    home = obs.get("home", {})
                    if home.get("result") == "html":
                        obs["label_check"] = wave_report.compare(
                            home.get("classification"), labels.get(obs["host"])
                        )
                payload = {"result": result, "visits": captures}
                stream.write(gzip.compress(json.dumps(payload).encode(), mtime=0))
            results[host] = result
            if result["end"] != "opt_out":
                failures = 0 if any(result["status"]) else failures + 1
            if failures >= 10 or pace.limits >= 2:
                (OUT / "STOP").touch()
            print(len(results), host, result["status"], result["end"], flush=True)
            if len(results) % 5 == 0:
                publish(baseline, results, OUT, len(cohort))

    try:
        async with asyncio.TaskGroup() as tasks:
            for host, stage in list(cohort.items())[:limit]:
                tasks.create_task(one(host, stage))
    finally:
        publish(baseline, results, OUT, len(cohort))
    if paused():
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
