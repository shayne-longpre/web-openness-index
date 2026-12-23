"""One fresh rules check and one exact landing GET for first-wave body-limit stops."""

import argparse
import asyncio
import base64
import hashlib
import json
import os
from dataclasses import replace
from datetime import UTC, datetime, timedelta

if __package__:
    from . import pilot_canary as canary
else:
    import pilot_canary as canary

pairs = canary.pairs
OUT = pairs.sources.OUT / "size-recheck"
# Reviewed original receipts, including policy, redirect chain and truncated prefix.
PINS = {
    "5173e41cb6afbb4932d20952c0f600d48f3e251ebb038cfdee32ce62e43b54f6",
    "113576eeb281e2211d30e6f54556ac0ce4eb2ea3218cd0d332da122a0bc00df3",
}
CONFIG = replace(
    canary.CONFIG, request_budget=2, max_response_bytes=2 * pairs.panel.CONFIG.max_response_bytes
)


def job(target, original, visit):
    host = target["host"]
    root = f"https://{host}/"
    if not visit or len(visit["requests"]) != 2:
        raise ValueError("missing original body-limit receipt")
    rules, page = visit["requests"]
    at = datetime.fromisoformat(page["at"])
    digest = hashlib.sha256(json.dumps(visit, sort_keys=True).encode()).hexdigest()
    hops = visit.get("redirects", [])
    if not (
        digest in PINS
        and target["review_status"] == "eligible"
        and target["url"] == root
        and host == visit["host"] == original["host"] == original["sample"]
        and original["source"] == visit["source"] == "crux-wave-1"
        and original["rules_outcome"] == "parsed"
        and rules["url"] == root + "robots.txt"
        and original["rules_status"] == rules["status"] == 200
        and not rules["truncated"]
        and original["page_status"] == page["status"] == 200
        and not (rules.get("error") or page.get("error"))
        and original["page_outcome"] == "truncated"
        and page["truncated"]
        and original["at"] == page["at"]
        and page["url"].startswith(root)
        and (hops[-1]["safe_redirect"] if hops else root) == page["url"]
        and at.tzinfo
        and datetime.now(UTC) - at >= timedelta(days=1)
    ):
        raise ValueError("not a reviewed body-limit stop")
    return dict(
        stage="size_recheck",
        source=original["source"],
        at=page["at"],
        entry=page["url"],
        primary={"measurement": original},
        digest=digest,
        config=CONFIG,
        max_hops=0,
        retain_capture=True,
        validate=validate_capture,
    )


def validate_capture(row, job):
    """Reconcile the retained files, dispatch summary and scored visit before reuse."""
    capture, m = row.get("capture") or {}, row["measurement"]
    requests = capture.get("requests", [])
    urls = [f"https://{row['host']}/robots.txt"]
    if row["end"] == "home":
        urls.append(job["entry"])
    times = [datetime.fromisoformat(r["at"]) for r in requests]
    if not (
        capture.get("host") == row["host"] == m["host"]
        and capture.get("end") == row["end"]
        and row["end"] in {"home", "rules_unknown", "excluded"}
        and (row["end"] != "excluded" or capture.get("denied_url") == job["entry"])
        and not capture.get("rules_redirects")
        and [r["url"] for r in requests] == urls
        and all(r.get("final_url", r["url"]) == r["url"] for r in requests)
        and [r["status"] for r in requests] == row["status"]
        and requests[0]["status"] == m["rules_status"]
        and requests[-1]["at"] == m["at"]
        and all(t.tzinfo for t in times)
        and datetime.fromisoformat(job["at"]) + timedelta(days=1) <= times[0] <= times[-1]
    ):
        raise ValueError("mismatched size recheck capture")
    for r in requests:
        body = (
            base64.b64decode(r["body_b64"], validate=True)
            if "body_b64" in r
            else r["text"].encode()
        )
        if len(body) > job["config"].max_response_bytes:
            raise ValueError("recheck exceeded byte limit")
        if body or (r is requests[0] and not r["error"]):
            digest = hashlib.sha256(body).hexdigest() if body else None
            if digest != r["sha256"]:
                raise ValueError("changed size recheck bytes")
    if m["page_outcome"] == "html" and not (
        len(requests) == 2
        and (requests[-1].get("body_b64") or requests[-1]["text"])
        and not requests[-1]["truncated"]
        and not requests[-1]["error"]
        and requests[-1]["status"] == 200
        and requests[-1]["sha256"] == m["html_sha256"]
    ):
        raise ValueError("missing or mismatched size recheck HTML")


def reviewed(targets, queue):
    jobs = {}
    with (pairs.sources.OUT / "panel.jsonl").open() as stream:
        for row in map(json.loads, stream):
            m, host = row["project"], row["sample"]
            if m["page_outcome"] == "truncated" and m["source"] == "crux-wave-1":
                if host in queue or host in jobs:
                    raise ValueError("overlapping recovery")
                t = targets[host]
                jobs[host] = job(t, m, pairs.sources.primary(t))
    if {j["digest"] for j in jobs.values()} != PINS:
        raise ValueError("changed body-limit cohort")
    return jobs


def apply(extra, targets, queue):
    if OUT.exists():
        jobs = reviewed(targets, queue)
        if extra.keys() & jobs.keys():
            raise ValueError("overlapping recovery")
        canary.apply(extra, jobs, OUT, previous="previous_size")


async def run(limit):
    targets, queue = pairs.plan()
    await canary.run(limit, targets, pairs.expansion(queue), reviewed(targets, queue), OUT)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--through", type=int, default=0, choices=range(len(PINS) + 1))
    os.umask(0o077)
    asyncio.run(run(cli.parse_args().through))
