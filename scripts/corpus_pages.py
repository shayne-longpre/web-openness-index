"""Shortlist private page candidates offline. No URL here is cleared for a live request."""

import argparse
import hashlib
import json
import os
import re
import subprocess
from collections import defaultdict
from collections.abc import Iterator
from importlib import import_module
from pathlib import Path
from typing import Any

from web_openness.corpus_hosts import source_host
from web_openness.domains import canonical_hostname
from web_openness.frame import selection_key
from web_openness.page_selection import _INDEX
from web_openness.reader_access import _NON_WORK

dolma = import_module("scripts.dolma3_sample" if __package__ else "dolma3_sample")

# No encoded paths, queries, credentials, fragments, ports, files or dot segments.
_PATH = re.compile(r"(?:/[A-Za-z0-9_-]+)+(?:\.html?|/)?")
_ACTION = re.compile(
    r"(?:^|[/_-])(?:action|activate|add|apply|approve|cancel|confirm|connect|create|delete"
    r"|donate|export|invite|login|logout|order|password|payment|purchase|redirect|remove"
    r"|reset|save|session|submit|token|unsubscribe|update|upload|verify)(?:[./_-]|$)"
    r"|[a-z0-9]{32,}",
    re.I,
)


def hosts(plan: Path) -> set[str]:
    rows = (
        [json.loads(line) for line in plan.read_text().splitlines() if line.strip()]
        if plan.suffix == ".jsonl"
        else json.loads(plan.read_bytes())["targets"]
    )
    selected = {canonical_hostname(row["host"]) for row in rows}
    if not selected or len(selected) != len(rows):
        raise ValueError("expected distinct, nonempty target hosts")
    return selected


def candidate(metadata: dict[str, Any], targets: set[str]) -> tuple[str, str] | None:
    host = source_host(metadata)
    if host not in targets:
        return None
    # Some Dolma records also carry a scheme-less normalized 'url'. Never promote it.
    urls = {
        s
        for k in ("warc_url", "WARC-Target-URI", "url")
        if isinstance(s := metadata.get(k), str) and "://" in s
    }
    if len(urls) != 1:
        return None
    url = urls.pop()
    path = url.removeprefix("https://" + host)
    if len(path) > 512 or not _PATH.fullmatch(path):
        return None
    if _NON_WORK.search(path) or _ACTION.search(path) or _INDEX.search(path.rstrip("/")):
        return None
    return host, url


def records(directory: Path) -> Iterator[dict[str, Any]]:
    _, selected = dolma.sample(directory / "dolma3-release.json")
    for name, digest in zip(selected, dolma.SHARD_HASHES, strict=True):
        path = directory / name.removeprefix("data/").replace("/", "--")
        with path.open("rb") as handle:
            if hashlib.file_digest(handle, "sha256").hexdigest() != digest:
                raise ValueError(f"wrong file: {path.name}")
        with subprocess.Popen(["zstd", "-dc", "--", str(path)], stdout=subprocess.PIPE) as proc:
            assert proc.stdout is not None
            for line in proc.stdout:
                yield json.loads(line)
            if proc.wait():
                raise ValueError(f"failed to decompress {path.name}")


def shortlist(
    plan: Path,
    directory: Path,
    *,
    seed: str,
    limit: int,
    top: bool = False,
    views: Path | None = None,
) -> dict[str, Any]:
    if not seed.strip() or type(limit) is not int or not 1 <= limit <= 10:
        raise ValueError("set a seed and a per-host limit from 1 to 10")
    targets = hosts(plan)
    by_host: dict[str, dict[str, int]] = defaultdict(dict)
    topics: dict[str, set[str]] = defaultdict(set)
    if views is None:
        metric = "observed_text_bytes"
        source = {"dolma3_revision": dolma.REV, "shards": dolma.SHARD_HASHES}
        for row in records(directory):
            meta = row["metadata"]
            if pair := candidate(meta, targets):
                host, url = pair
                counts = by_host[host]
                counts[url] = counts.get(url, 0) + len(row["text"].encode("utf-8"))
                topic = meta.get("weborganizer_max")
                if isinstance(topic, str) and re.fullmatch(r"__label__[a-z_]+", topic):
                    topics[url].add(topic.removeprefix("__label__"))
    else:
        metric = "measured_pageviews"
        raw = views.read_bytes()
        data = json.loads(raw)
        if (
            not isinstance(data, dict)
            or not isinstance(data.get("pages"), list)
            or not all(
                isinstance(data.get(k), str) and data[k].strip() for k in ("source", "period")
            )
        ):
            raise ValueError("provide the pageview source, period and list of pages")
        source = {
            "name": data["source"],
            "period": data["period"],
            "sha256": hashlib.sha256(raw).hexdigest(),
        }
        seen = set()
        for row in data["pages"]:
            if not isinstance(row, dict):
                raise ValueError("expected pageview objects")
            address, count = row.get("url"), row.get("views")
            if (
                not isinstance(address, str)
                or not address.strip()
                or address in seen
                or type(count) is not int
                or count < 0
            ):
                raise ValueError("expected unique URLs and nonnegative integer views")
            seen.add(address)
            if pair := candidate({"url": address}, targets):
                by_host[pair[0]][address] = count

    results = []
    for host in sorted(targets):
        counts = by_host[host]
        chosen = sorted(counts, key=lambda u: (-counts[u] if top else 0, selection_key(seed, u), u))
        pages = [
            {"url": u, metric: counts[u], "archive_topics": sorted(topics.get(u, set()))}
            for u in chosen[:limit]
        ]
        results.append(
            {
                "host": host,
                "eligible": len(counts),
                "page_probability": len(pages) / len(counts) if counts and not top else None,
                "pages": pages,
            }
        )
    return {
        "source": source,
        "metric": metric,
        "selection": "descriptive_top" if top else "uniform",
        "seed": seed,
        "limit": limit,
        "targets": results,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plan", type=Path, help="study plan JSON or pilot JSONL")
    parser.add_argument("output", type=Path, help="new private JSON file, outside version control")
    parser.add_argument("--catalogs", type=Path, default=Path("data/catalogs"))
    parser.add_argument(
        "--views", type=Path, help="local JSON with source, period, pages (url, views)"
    )
    parser.add_argument("--seed", default="pages-1")
    parser.add_argument("-k", type=int, default=1)
    parser.add_argument("--top", action="store_true", help="highest mass, not a probability sample")
    args = parser.parse_args()
    panel = shortlist(
        args.plan, args.catalogs, seed=args.seed, limit=args.k, top=args.top, views=args.views
    )
    with open(args.output, "x", opener=lambda path, flags: os.open(path, flags, 0o600)) as stream:
        json.dump(panel, stream, indent=2)
        stream.write("\n")
    rows = panel["targets"]
    print(
        json.dumps(
            {
                "hosts": len(rows),
                "covered": sum(bool(r["pages"]) for r in rows),
                "eligible": sum(r["eligible"] for r in rows),
                "selected": sum(len(r["pages"]) for r in rows),
            }
        )
    )


if __name__ == "__main__":
    main()
