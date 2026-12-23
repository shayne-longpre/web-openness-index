"""Read exact HTTPS records from Common Crawl, never from the sampled sites.

Save https://data.commoncrawl.org/cc-index/collections/CC-MAIN-YYYY-WW/indexes/cluster.idx
as cc-YYYY-WW.idx in the pilot output directory. Run --blocks, then --records, then
neither to report offline. December is the baseline; November fills only its gaps.
"""

import argparse
import asyncio
import fcntl
import gzip
import hashlib
import io
import json
import os
import re
import time
from bisect import bisect_right
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import UTC, datetime

import httpx

from web_openness.site_identity import external_host

if __package__:
    from . import crux_pilot
    from .pilot_sources import OUT
    from .wave_report import write
else:
    import crux_pilot
    from pilot_sources import OUT
    from wave_report import write


@dataclass(frozen=True)
class Release:
    crawl: str
    index_hash: str
    inventory_hash: str

    @property
    def tag(self):
        return self.crawl.removeprefix("CC-MAIN-")

    @property
    def base(self):
        return f"cc-index/collections/{self.crawl}/indexes/"

    @property
    def cache(self):
        return OUT / self.crawl

    def is_warc(self, name):
        return re.fullmatch(
            rf"crawl-data/{self.crawl}/segments/[0-9]+(?:\.[0-9]+)?/(?:warc|robotstxt)/"
            r"CC-MAIN-[0-9-]+\.warc\.gz",
            name,
        )


# SHA-256 of the official cluster.idx and of the screened, ordered host list.
DECEMBER = Release(
    "CC-MAIN-2026-51",
    "6e58ab92114192adb2668d6781dc7c91f4d3180d44532ba31bc5aaab58fb4f34",
    "1960e7596b999a781db788b035fd734b6faab08abe3773a4bab5a6728b5ca44e",
)
NOVEMBER = Release(
    "CC-MAIN-2026-47",
    "da44edc02f8e026a6f3a23839ab4588f97355b1eea414e3324fb6854f4219b63",
    "63569996da931d2f110945d4830a37ce6f4a6f260e6232a2ab37c6230c2e2e0a",
)
RELEASES = {r.crawl: r for r in (DECEMBER, NOVEMBER)}
# UTC capture bounds from https://index.commoncrawl.org/collinfo.json.
CAPTURE_WINDOWS = {
    DECEMBER.crawl: ("20261201074856", "20261214083856"),
    NOVEMBER.crawl: ("20261106121738", "20261119075309"),
}


def blocks(hosts, index, release=DECEMBER):
    """The public index folds www into its sort key. Require the exact URL later."""
    result = defaultdict(set)
    for host in hosts:
        key = ",".join(reversed(host.removeprefix("www.").split("."))) + ")/"
        for path in ("", "robots.txt"):
            i = bisect_right(index, (key + path + " ~").encode()) - 1
            if i < 0:
                continue
            _, name, start, size, _ = index[i].split(b"\t")
            if not re.fullmatch(rb"cdx-\d{5}\.gz", name):
                raise ValueError("unexpected index shard")
            result[(release.base + name.decode(), int(start), int(size))].add(
                "https://" + host + "/" + path
            )
    return result


def matches(blob, wanted, release=DECEMBER):
    with gzip.GzipFile(fileobj=io.BytesIO(blob)) as stream:
        raw = stream.read(8_000_001)
    if len(raw) > 8_000_000:
        raise ValueError("unexpectedly large index block")
    latest = {}
    for line in raw.splitlines():
        _, timestamp, data = line.split(b" ", 2)
        if b'"url": "https://' not in data:
            continue
        row = json.loads(data)
        url = row["url"]
        if (
            url in wanted
            and release.is_warc(row.get("filename", ""))
            and row.get("status", "").isdigit()
            and row.get("digest")
            and timestamp.decode() > latest.get(url, {}).get("timestamp", "")
        ):
            latest[url] = {**row, "timestamp": timestamp.decode()}
    return latest


class Bucket:
    """Serial, bounded byte ranges on immutable public objects; never query the search API."""

    def __init__(self, client, release=DECEMBER):
        self.client = client
        self.release = release
        self.next_start = 0

    async def read(self, name, start, size):
        if not (start >= 0 and 0 < size <= 1_500_000):
            raise ValueError("out-of-bounds range")
        if not (
            re.fullmatch(self.release.base + r"cdx-\d{5}\.gz", name) or self.release.is_warc(name)
        ):
            raise ValueError("unexpected archive path")
        await asyncio.sleep(max(0, self.next_start - time.monotonic()))
        if any((d / "STOP").exists() for d in (OUT, self.release.cache, crux_pilot.OUT)):
            raise SystemExit("Archive paused.")
        self.next_start = time.monotonic() + 0.5
        span = f"{start}-{start + size - 1}"
        headers = {"Range": "bytes=" + span, "Accept-Encoding": "identity"}
        async with self.client.stream(
            "GET", "https://data.commoncrawl.org/" + name, headers=headers
        ) as response:
            if (
                response.status_code != 206
                or not response.headers.get("content-range", "").startswith(f"bytes {span}/")
                or response.headers.get("content-length") != str(size)
            ):
                raise ValueError(f"unexpected archive response: {response.status_code}")
            data = b"".join([chunk async for chunk in response.aiter_raw()])
            if len(data) != size:
                raise ValueError("short archive read")
            return data


def covered_hosts(seen):
    return {
        h
        for h, records in seen.items()
        if any(
            c["status"] in {"observed", "no_evidence"}
            for r in records.values()
            for c in r["cells"].values()
        )
    }


def december_coverage():
    rows = [json.loads(line) for line in (OUT / "history.jsonl").read_text().splitlines()]
    if any(
        item["release"] != DECEMBER.crawl or item["host"] != row["sample"]
        for row in rows
        for item in row["captures"].values()
    ):
        raise ValueError("wrong December captures")
    return covered_hosts({row["sample"]: row["captures"] for row in rows})


def inventory(release=DECEMBER, *, freeze=False):
    """Pin each wave once. Updated matrix results must not invalidate old receipts."""
    targets, _ = crux_pilot.plan()
    rows = [json.loads(line) for line in (OUT / "matrix.jsonl").read_text().splitlines()]
    if [(r["sample"], r["review"]) for r in rows] != [
        (t["host"], t["review_status"]) for t in targets
    ]:
        raise ValueError("mismatched sample")
    eligible = [r for r in rows if r["review"] != "opt_out"]
    path = release.cache / "inventory.txt"
    if path.exists():
        hosts = path.read_text().splitlines()
    elif release == DECEMBER:
        hosts = [
            r["sample"] for r in eligible if not r.get("rules_known") or r["outcome"] != "html"
        ]
    else:
        prior = december_coverage()
        hosts = [r["sample"] for r in eligible if not r["measured"] and r["sample"] not in prior]
    body = "\n".join(hosts) + "\n"
    if hashlib.sha256(body.encode()).hexdigest() != release.inventory_hash or (
        set(hosts) - {r["sample"] for r in eligible}
    ):
        raise ValueError("archive sample changed")
    if freeze and not path.exists():
        write(path, body)
    return hosts


async def collect_index(bucket, limit):
    release = bucket.release
    data = (OUT / f"cc-{release.tag}.idx").read_bytes()
    if hashlib.sha256(data).hexdigest() != release.index_hash:
        raise ValueError("wrong release or damaged index")
    jobs = blocks(inventory(release, freeze=True), data.splitlines(), release)
    directory = release.cache / "index"
    directory.mkdir(mode=0o700, exist_ok=True)
    counts = Counter()
    for i, ((name, start, size), wanted) in enumerate(jobs.items(), 1):
        if i > limit:
            break
        path = directory / f"{name.split('/')[-1]}-{start}.json"
        if not path.exists():
            entries = matches(await bucket.read(name, start, size), wanted, release)
            write(path, json.dumps({"wanted": sorted(wanted), "entries": entries}))
        cached = json.loads(path.read_bytes())
        if set(cached["wanted"]) != wanted:
            raise ValueError("archive sample changed")
        counts.update("rules" if u.endswith("robots.txt") else "page" for u in cached["entries"])
        if i % 50 == 0 or i == min(len(jobs), limit):
            print(i, "of", len(jobs), dict(counts), flush=True)


def _indexed_entries(release):
    wanted = {f"https://{h}/{p}" for h in inventory(release) for p in ("", "robots.txt")}
    for path in sorted((release.cache / "index").glob("*.json")):
        block = json.loads(path.read_bytes())
        for url, entry in block["entries"].items():
            if (
                entry.get("url") != url
                or url not in wanted
                or url not in block["wanted"]
                or not release.is_warc(entry.get("filename", ""))
            ):
                raise ValueError("unexpected or duplicate archived address")
            wanted.remove(url)
            yield url, entry


def index_outcomes(release, *, include_redirect_sites=False):
    """Status for each exact URL in the cached index, not verified body evidence."""
    if release not in RELEASES.values():
        raise ValueError("unknown archive release")
    start, end = CAPTURE_WINDOWS[release.crawl]
    outcomes = {}
    for url, entry in _indexed_entries(release):
        stamp, status = entry.get("timestamp"), entry.get("status")
        if not (
            isinstance(stamp, str)
            and re.fullmatch("[0-9]{14}", stamp)
            and start <= stamp <= end
            and isinstance(status, str)
            and re.fullmatch("[1-5][0-9]{2}", status)
        ):
            raise ValueError("invalid archive timestamp or status")
        at = datetime.strptime(stamp, "%Y%m%d%H%M%S").replace(tzinfo=UTC)
        host, path = url.removeprefix("https://").split("/")
        kind = "rules" if path else "page"
        result = {"status": int(status), "at": at.isoformat()}
        if (
            include_redirect_sites
            and result["status"] in {301, 302, 303, 307, 308}
            and isinstance(location := entry.get("redirect"), str)
            and (dest := external_host(url, location))
        ):
            result["redirect_host"] = dest
        outcomes.setdefault(host, {})[kind] = result
    return outcomes


def record_plan(release=DECEMBER):
    # No ambiguous hostname joins, no third-party targets, no media or redirect bodies.
    entries = {}
    for url, entry in _indexed_entries(release):
        rules = url.endswith("/robots.txt")
        if (
            entry["status"] in ({"200", "404", "410"} if rules else {"200"})
            and entry["mime"] in {"text/html", "application/xhtml+xml", "text/plain"}
            and ("/robotstxt/" in entry["filename"]) == rules
            and 0 < int(entry["length"]) <= 1_500_000
        ):
            entries[url] = entry
    return entries


async def collect_records(bucket, limit):
    if __package__:
        from .archive_evidence import assess
        from .pilot_warc import read_record
    else:
        from archive_evidence import assess
        from pilot_warc import read_record
    release = bucket.release
    directory = release.cache / "records"
    directory.mkdir(mode=0o700, exist_ok=True)
    plan = record_plan(release)
    counts = Counter()
    for url, entry in plan.items():
        key = hashlib.sha256(url.encode()).hexdigest()
        path = directory / (key + ".json")
        if path.exists():
            continue
        if counts.total() >= limit:
            break
        host = url.split("/")[2]
        kind = "rules" if url.endswith("/robots.txt") else "page"
        data = await bucket.read(entry["filename"], int(entry["offset"]), int(entry["length"]))
        try:
            receipt = read_record(data, entry)
        except ValueError:
            result = {"host": host, "cells": {}, "outcome": "unverified"}
        else:
            result = await assess(
                host, receipt if kind == "rules" else None, receipt if kind == "page" else None
            )
            result["outcome"] = "measured" if result["cells"] else "inconclusive"
        result.update(kind=kind, release=release.crawl, digest=entry["digest"])
        write(path, json.dumps(result) + "\n")
        counts[result["outcome"]] += 1
        if counts.total() % 50 == 0:
            print(dict(counts), flush=True)
        if counts.total() >= 10 and counts["unverified"] > counts.total() / 2:
            raise SystemExit("Review rejected archive records before continuing.")
    print("Indexed candidates:", len(plan), "New:", dict(counts))


def report(release=DECEMBER):
    """Count each hostname once, with independent campaign and historical denominators."""
    plan = record_plan(release)
    primary = {
        r["sample"]: r
        for line in (OUT / "matrix.jsonl").read_text().splitlines()
        if (r := json.loads(line))
    }
    seen = defaultdict(dict)
    outcomes = Counter()
    for path in (release.cache / "records").glob("*.json"):
        item = json.loads(path.read_bytes())
        host, kind = item["host"], item["kind"]
        url = f"https://{host}/" + {"rules": "robots.txt", "page": ""}[kind]
        if (
            item["release"] != release.crawl
            or url not in plan
            or plan[url]["digest"] != item["digest"]
            or kind in seen[host]
        ):
            raise ValueError("historical source mismatch")
        seen[host][kind] = item
        outcomes[item["outcome"]] += 1
    covered = covered_hosts(seen)
    prior = december_coverage() if release == NOVEMBER else set()
    missing = {h for h, r in primary.items() if not r["measured"]} - prior
    extra = covered & missing
    counts = {
        "release": release.crawl,
        "index_blocks": len(list((release.cache / "index").glob("*.json"))),
        "indexed_candidates": len(plan),
        "records": outcomes,
        "historical_domains": len(covered),
        "only_historical": len(extra),
        "only_historical_by_review": Counter(primary[h]["review"] for h in extra),
        "rules": sum(
            "crawler.purpose_policies" in r.get("rules", {}).get("cells", {}) for r in seen.values()
        ),
        "pages": sum(
            "human.paywall_detected" in r.get("page", {}).get("cells", {}) for r in seen.values()
        ),
        "neither": len(missing - extra),
    }
    stem = "history" if release == DECEMBER else f"history-{release.tag}"
    write(
        OUT / f"{stem}.jsonl",
        "".join(
            json.dumps({"sample": host, "captures": seen[host]}, sort_keys=True) + "\n"
            for host in sorted(seen)
        ),
    )
    write(OUT / f"{stem}-counts.json", json.dumps(counts, indent=2, sort_keys=True) + "\n")
    return counts


async def main(blocks_limit, records_limit, release=DECEMBER):
    release.cache.mkdir(mode=0o700, exist_ok=True)
    if not blocks_limit and not records_limit:
        print(json.dumps(report(release)))
        return
    with (release.cache / (".records.lock" if records_limit else ".lock")).open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        async with httpx.AsyncClient(
            timeout=25, trust_env=False, headers={"User-Agent": crux_pilot.CONFIG.user_agent}
        ) as client:
            if records_limit:
                await collect_records(Bucket(client, release), records_limit)
            elif blocks_limit:
                await collect_index(Bucket(client, release), blocks_limit)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--release", choices=RELEASES, default=DECEMBER.crawl)
    group = cli.add_mutually_exclusive_group()
    group.add_argument("--blocks", type=int, default=0)
    group.add_argument("--records", type=int, default=0)
    os.umask(0o077)
    args = cli.parse_args()
    asyncio.run(main(args.blocks, args.records, RELEASES[args.release]))
