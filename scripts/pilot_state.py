"""Local visit claims and restart limits shared by the redirect and Chrome pilots."""

import gzip
import json
import time
from datetime import datetime


def load_results(cohort, directory):
    """Never silently retry a claim, even if the process died before writing a receipt."""
    results = {}
    for path in sorted(directory.glob("*.json.gz"), key=lambda p: p.lstat().st_mtime_ns):
        if path.is_symlink() or not path.is_file():
            raise ValueError("invalid receipt path")
        if not path.stat().st_size:
            # A crash after the exclusive claim may have sent a request already.
            host = path.name.removesuffix(".json.gz")
            if host not in cohort:
                raise ValueError("unknown interrupted visit")
            results[host] = dict(
                host=host,
                stage=cohort[host]["stage"],
                end="interrupted",
                dispatch=[],
                status=[],
                observations=[],
            )
            continue
        with gzip.open(path) as stream:
            saved = json.load(stream)["result"]
        host = saved["host"]
        if (
            host not in cohort
            or cohort[host]["stage"] != saved["stage"]
            or path.name != host + ".json.gz"
            or cohort[host].get("entry") != saved.get("entry")
        ):
            raise ValueError("unexpected recovery receipt")
        results[host] = saved
    return results


def restore_pacing(pace, results):
    """Translate saved UTC dispatches and completed 429 receipts to the monotonic clock."""
    failures = 0
    deadline = 0
    for host, row in results.items():
        for value in row["dispatch"]:
            stamp = datetime.fromisoformat(value)
            if stamp.tzinfo is None:
                raise ValueError("missing dispatch timezone")
            deadline = max(deadline, stamp.timestamp() + pace.interval)
        if 429 in row["status"]:
            pace.limits += row["status"].count(429)
            receipt = pace.directory / (host + ".json.gz")
            deadline = max(deadline, receipt.stat().st_mtime + 60)
        if row["end"] not in {"opt_out", "interrupted"}:
            failures = 0 if any(row["status"]) else failures + 1
    if pace.limits >= 2 or failures >= 10:
        raise SystemExit("Review prior rate limits or consecutive failures before resuming.")
    pace.next_start = time.monotonic() + max(0, deadline - time.time())
    return failures
