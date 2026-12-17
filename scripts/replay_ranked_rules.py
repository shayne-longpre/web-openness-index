"""First-release pilot: replay existing root rules by Tranco rank, never visit a site."""

import asyncio
import csv
import hashlib
import json
from itertools import islice
from pathlib import Path
from urllib.parse import urlsplit

import httpx

from web_openness.config import ScanConfig
from web_openness.pipeline import Scanner
from web_openness.probes import RobotsProbe

ROOT = Path(__file__).resolve().parents[1]
LIST = ROOT / "data/catalogs/PY4VJ.csv"
CAPTURES = ROOT / "data/validation"
CUTOFF = "2026-12-17T01:15:00+00:00"


def frame():
    """Use the earliest record, including errors. Never substitute a successful later try."""
    with LIST.open(newline="") as rows:
        ranks = {host: int(rank) for rank, host in islice(csv.reader(rows), 100_000)}
    selected = {}
    for path in sorted(CAPTURES.glob("*/*-inputs.json")):
        for record in json.loads(path.read_bytes()):
            url = urlsplit(record["requested_url"])
            if url.path != "/robots.txt" or not url.hostname:
                continue
            key = url.hostname.removeprefix("www.")
            when = record.get("observed_at")
            if key not in ranks or not when or when >= CUTOFF:
                continue
            rank = ranks[key]
            if rank not in selected or when < selected[rank]["observed_at"]:
                selected[rank] = record
    return sorted(selected.items())


async def replay(rank, record):
    url = record["requested_url"]
    row = dict(
        rank=rank,
        host=urlsplit(url).hostname,
        date_utc=record["observed_at"][:10],
        status=record["status"],
        sha256=record["sha256"],
        excluded=None,
    )
    if record["error"] or record["truncated"] or record["final_url"] != url:
        return row
    body = record["text"].encode()
    if hashlib.sha256(body).hexdigest() != record["sha256"]:
        raise ValueError(f"Body hash differs: {url}")

    def respond(request):
        if str(request.url) != url:
            raise AssertionError("not the recorded robots request")
        return httpx.Response(
            record["status"],
            content=body,
            headers={
                name: value
                for name, value in record["headers"].items()
                if name in {"content-type", "cf-mitigated", "x-amzn-waf-action"}
            },
        )

    result = await Scanner(
        ScanConfig(request_budget=1, transient_retry_limit=0, politeness_db_path=None),
        probes=(RobotsProbe(),),
        transport=httpx.MockTransport(respond),
    ).scan(url)
    if result.errors or result.request_count != 1:
        raise ValueError(f"Could not replay {url}")
    panel = result.observations["crawler.purpose_policies"].value
    if panel is not None:
        row["excluded"] = {key: len(group["disallowed"]) for key, group in panel.items()}
    return row


async def pilot():
    rows = [await replay(rank, record) for rank, record in frame()]
    if not rows:
        raise ValueError("No matching private captures")
    bands = []
    for lo, hi in ((1, 1000), (1001, 10_000), (10_001, 100_000)):
        part = [r for r in rows if lo <= r["rank"] <= hi]
        known = [r["excluded"] for r in part if r["excluded"] is not None]
        bands.append(
            dict(
                ranks=[lo, hi],
                attempted=len(part),
                comparable=len(known),
                unavailable=len(part) - len(known),
                any_excluded={k: sum(d[k] > 0 for d in known) for k in known[0]} if known else {},
            )
        )
    return dict(
        scope="All retained robots captures matching Tranco PY4VJ top 100k, ignoring one www. "
        "for joining only. First capture per rank, rules evaluated at / on that host. "
        "Selected for earlier tests; not a population estimate.",
        cutoff_utc=CUTOFF,
        live_requests=0,
        bands=bands,
        rows=rows,
    )


if __name__ == "__main__":
    print(json.dumps(asyncio.run(pilot()), indent=2))
