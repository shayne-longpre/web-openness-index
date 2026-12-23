"""Bounded, home-only collection of the reviewed study sample. No arbitrary input URLs."""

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

import httpx

from web_openness.domain_labels import load_labels
from web_openness.governance import CeaseList
from web_openness.safety import URLSafetyError, validate_public_url
from web_openness.site_catalog import digest
from web_openness.study import domain_of

if __package__:
    from . import static_pilot as pilot
else:
    import static_pilot as pilot

ROOT = Path(__file__).resolve().parents[1]
PLAN = ROOT / "data/catalogs/wave-1-reviewed.json"
LABELS = ROOT / "validation/wave-1-labels.jsonl"
OUT = ROOT / "data/validation/wave-1"
CONFIG = replace(pilot.CONFIG, request_budget=2)
CANARY = ("unl.edu", "colorlib.com", "linear.app", "wikipedia.org", "nist.gov")
# Additional archive-only holds from the directory review. These are exclusions,
# not assertions about the site's current content.
HOLD = set(
    [
        "androidmo.im",
        "arabshentai.com",
        "bucetaflix.com",
        "buumal.com",
        "fap-guru.name",
        "hornyleak.tv",
        "javmyanmar.com",
        "jennymovies.com",
        "letsporn.com",
        "napiszex.com",
        "nuevapasion.com",
        "nunuporn.com",
        "pimpbunny.com",
        "pornktube.io",
        "trahkino.cc",
        "xxxbp.pro",
        "yaoimangaonline.com",
        "escortify.co.nz",
        "quax.cam",
        "xnhau.city",
        "kayatan.vip",
        "av380.net",
        "24videos.space",
        "kain-semprot.store",
    ]
)


def frame():
    if digest(PLAN) != "d9f99778de32513a71e1b2351913e44e4da88bf5eda3ce5967ad1bcddcd552e4":
        raise ValueError("changed wave plan; review before collection")
    plan = json.loads(PLAN.read_bytes())
    if digest(LABELS) != plan["sources"]["labels"]:
        raise ValueError("changed classifications")
    labels = load_labels(LABELS)
    held = HOLD | {h for h, r in labels.items() if "adult" in (r.topic, r.function)}
    hosts = [t["host"] for t in plan["targets"]]
    if (
        len(hosts) != 1000
        or len({domain_of(h) for h in hosts}) != 1000
        or not held.union(CANARY).issubset(hosts)
        or held.intersection(CANARY)
    ):
        raise ValueError("unexpected sample or exclusions")
    return [*CANARY, *(h for h in hosts if h not in CANARY)], held


class WaveTransport(pilot.PacedTransport):
    def __init__(self, pace):
        # The pool sees the pinned IP, not the hostname. Each serial GET needs
        # a fresh TLS handshake in case a sibling shares the previous address.
        super().__init__(pace, limits=httpx.Limits(max_keepalive_connections=0))

    async def prepare(self, request):
        # Pin the checked public address through connect; keep original HTTP Host
        # and TLS identity. A DNS change cannot redirect this request to a LAN.
        try:
            timeout = request.extensions.get("timeout", {}).get("connect") or CONFIG.timeout_seconds
            public = await validate_public_url(request.url, timeout=timeout)
        except URLSafetyError as exc:
            raise httpx.ConnectError("public destination check failed") from exc
        address = next((ip for ip in public if ":" not in ip), public[0])
        host = request.url.raw_host.decode("ascii")
        return httpx.Request(
            "GET",
            request.url.copy_with(host=address),
            headers=request.headers,
            extensions={**request.extensions, "sni_hostname": host},
        )


async def run(limit, results=None):
    hosts, held = frame()
    cease = CeaseList.load(pilot.CEASE)
    pace = pilot.Pace(OUT, interval=2.75)
    slots = asyncio.Semaphore(3)
    stop = OUT / "STOP"
    failures = 0

    async def one(host):
        nonlocal failures
        async with slots:
            path = OUT / (host + ".json.gz")
            if path.exists() or stop.exists() or pace.limits >= 2:
                return
            row = {"host": host, "end": "rules", "requests": [], "dispatch": []}
            with path.open("xb") as stream:
                if host in held:
                    row["end"] = "held_archive_only"
                elif cease.blocks(host):
                    row["end"] = "opt_out"
                else:
                    transport = WaveTransport(pace)
                    try:
                        async with asyncio.timeout(100):
                            row = await pilot.visit(host, transport, None, row, config=CONFIG)
                    except (pilot.PilotStopped, TimeoutError):
                        row["end"] = "interrupted"
                    finally:
                        row["dispatch"] = transport.dispatch
                    statuses = [item["status"] for item in row["requests"]]
                    failures = 0 if any(statuses) else failures + 1
                    if failures >= 10 or pace.limits >= 2:
                        stop.touch()
                stream.write(gzip.compress(json.dumps(row).encode(), mtime=0))
            print(host, row["end"], [r["status"] for r in row["requests"]], flush=True)
            if results is not None:
                await results.add(host)
                if len(results.rows) % 10 == 0:
                    results.publish()

    async with asyncio.TaskGroup() as tasks:
        for host in hosts[:limit]:
            tasks.create_task(one(host))
    if results is not None:
        results.publish()
    if stop.exists() or pace.limits >= 2:
        raise SystemExit("Wave paused. Review rate limits, failures and opt-outs before resuming.")


async def collect(limit):
    if __package__:
        from .wave_report import current
    else:
        from wave_report import current

    hosts, _ = frame()
    results = await current()
    gate = 25 if limit == 1000 else 5 if limit == 25 else 0
    if any(host not in results.rows for host in hosts[:gate]):
        raise SystemExit(f"Review the first {gate} visits before expanding.")
    await run(limit, results)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--through", type=int, choices=(5, 25, 1000), required=True)
    cli.add_argument("--background", action="store_true", help="one local run; no scheduling")
    args = cli.parse_args()
    os.umask(0o077)
    OUT.mkdir(parents=True, exist_ok=True, mode=0o700)
    if args.background:
        with (OUT / "collection.log").open("a") as log:
            child = subprocess.Popen(
                [sys.executable, str(Path(__file__).resolve()), "--through", str(args.through)],
                cwd=ROOT,
                start_new_session=True,
                stdin=subprocess.DEVNULL,
                stdout=log,
                stderr=subprocess.STDOUT,
            )
        print(f"Started PID {child.pid}; check {OUT / 'collection.log'}")
        sys.exit()
    with (OUT / ".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        asyncio.run(collect(args.through))
