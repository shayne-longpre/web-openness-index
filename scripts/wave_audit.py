"""Audit saved robots + homepage receipts. No requests, raw URLs or body text in output."""

import argparse
import gzip
import json
import re
import zlib
from collections import Counter, defaultdict
from datetime import datetime
from functools import lru_cache
from itertools import pairwise
from pathlib import Path
from types import SimpleNamespace

from web_openness.domains import canonical_hostname

if __package__:
    from .replay_static_pilot import disposition
else:
    from replay_static_pilot import disposition


def outcome(record):
    # Use the same HTTP and challenge semantics as replay, without parsing private page text.
    code = record["status"]
    if code is not None and (type(code) is not int or not 100 <= code < 600):
        raise ValueError("invalid status")
    error = record["error"]
    if error and not re.fullmatch(r"[A-Za-z]{1,48}", error):
        error = "other_error"
    return disposition(
        SimpleNamespace(
            status_code=code,
            error=error,
            headers=record["headers"],
            truncated=record["truncated"],
            body=bool(record.get("body_b64") or record["text"]),
        )
    )


@lru_cache(maxsize=1024)
def inspect_capture(path, host, modified_ns):
    # Cache only derived counts, keyed by the on-disk version, not page bodies.
    with gzip.open(path) as stream:
        row = json.load(stream)
    records, end = row["requests"], row["end"]
    root = f"https://{host}/"
    if row["host"] != host or not re.fullmatch(r"[a-z_]{1,48}", end):
        raise ValueError("invalid receipt")
    if [r["url"] for r in records] != [root + "robots.txt", root][: len(records)]:
        raise ValueError("unexpected request sequence")
    times = [datetime.fromisoformat(t) for t in row.get("dispatch", [])]
    if any(t.tzinfo is None for t in times):
        raise ValueError("missing timezone")
    counters = Counter(recorded=1)
    if end.startswith("held_") or end == "opt_out":
        counters["held"] = 1
        if records or times:
            counters["held_with_activity"] = 1
    elif end == "rules_unknown":
        counters["rules_unknown"] = 1
    if len(times) > 2:
        counters["over_budget"] = 1
    if any((b - a).total_seconds() < 9.95 for a, b in pairwise(times)):
        counters["short_host_gaps"] = 1
    codes = [r["status"] for r in records]
    results = [outcome(r) for r in records]
    counters["responses"] = sum(code is not None for code in codes)
    if len(times) < counters["responses"] or ("dispatch" not in row and records):
        counters["incomplete_dispatch_history"] = 1
    if 429 in codes:
        counters["rate_limited"] = 1
    if records:
        if results[0] == "redirect":
            counters["rules_redirect"] = 1
        if end == "excluded" or len(records) == 2:
            if (
                codes[0] not in {200, 404, 410}
                or records[0]["error"]
                or records[0]["truncated"]
                or results[0] == "challenge_or_ambiguous"
            ):
                counters["unexpected_policy_path"] = 1
            else:
                counters["rules_known"] = 1
                results[0] = "parsed" if codes[0] == 200 else "missing"
        elif results[0] in {"html", "other_body"}:
            results[0] = "unconfirmed"
    if len(records) == 2:
        counters["home_recorded"] = 1
        if results[1] == "html" and not counters["rules_known"]:
            results[1] = "unconfirmed"
        if results[1] in {"html", "redirect"}:
            counters["home_" + results[1]] = 1
    return end, counters, times, codes, results


def audit(plan, directory):
    targets = plan["targets"]
    hosts = {t["host"] for t in targets}
    if (
        len(hosts) != plan["size"]
        or len(hosts) != len(targets)
        or any(canonical_hostname(h) != h for h in hosts)
    ):
        raise ValueError("expected one row per canonical host")
    if not directory.is_dir():
        raise NotADirectoryError(directory)
    if {p.name.removesuffix(".json.gz") for p in directory.glob("*.json.gz")} - hosts:
        raise ValueError("unplanned captures")
    groups = defaultdict(Counter)
    ends, statuses = Counter(), Counter()
    stages = {"rules": Counter(), "home": Counter()}
    starts = []
    for target in targets:
        group = groups[target["stratum"]]
        group["planned"] += 1
        host = target["host"]
        path = directory / (host + ".json.gz")
        if not path.exists():
            group["pending"] += 1
            continue
        stat = path.stat()
        if not stat.st_size:
            group["empty_or_active"] += 1
            continue
        try:
            end, counts, times, codes, results = inspect_capture(path, host, stat.st_mtime_ns)
        except EOFError:
            group["partial"] += 1
            continue
        except (gzip.BadGzipFile, zlib.error, ValueError, TypeError, KeyError, AttributeError):
            group["invalid"] += 1
            continue
        group.update(counts)
        if counts["home_html"] and not target.get("review", {}).get("reviewed_function"):
            group["html_without_prior_labels"] += 1
        ends[end] += 1
        starts.extend(times)
        statuses.update(str(code) for code in codes if code is not None)
        for stage, result in zip(stages.values(), results, strict=False):
            stage[result] += 1
    total = sum(groups.values(), Counter())
    gaps = [(b - a).total_seconds() for a, b in pairwise(sorted(starts))]
    return {
        "total": total,
        "by_stratum": dict(groups),
        "end": ends,
        "http": statuses,
        **stages,
        "recorded_fraction": round(total["recorded"] / len(hosts), 4) if hosts else None,
        "stop_file": (directory / "STOP").exists(),
        "dispatches_logged": len(starts),
        "min_global_gap_s": round(min(gaps), 3) if gaps else None,
        "short_global_gaps": sum(gap < 2.45 for gap in gaps),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plan", type=Path)
    parser.add_argument("directory", type=Path)
    args = parser.parse_args()
    print(
        json.dumps(
            audit(json.loads(args.plan.read_bytes()), args.directory), indent=2, sort_keys=True
        )
    )
