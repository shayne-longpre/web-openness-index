"""Audit a reproducible subset of a frozen study using Radar only, never the websites."""

import argparse
import fcntl
import json
from datetime import UTC, datetime
from pathlib import Path

import httpx

from web_openness.catalogs import ReferenceClient
from web_openness.domains import canonical_hostname
from web_openness.frame import selection_key

if __package__:
    from .refresh_catalogs import cloudflare_token
else:
    from refresh_catalogs import cloudflare_token


def fetch(radar, domain):
    """Only a real lookup miss is cacheable. Stop on quota, authentication or schema errors."""
    try:
        row = radar.domain(domain)
    except httpx.HTTPStatusError as exc:
        if exc.response.status_code != 404:
            raise
        row = {"domain": domain, "status": 404}
    row["retrieved_at"] = datetime.now(UTC).isoformat()
    return row


def cached(directory, domains):
    """Return only exact-domain records, including dated 404s and empty category lists."""
    result = {}
    for domain in domains:
        path = directory / (canonical_hostname(domain) + ".json")
        if not path.exists():
            continue
        row = json.loads(path.read_bytes())
        at = row["retrieved_at"]
        if row["domain"] != domain or not datetime.fromisoformat(at).tzinfo:
            raise ValueError("mismatched Radar cache record")
        if row.get("status") == 404:
            result[domain] = dict(observed_at=at, status="not_listed", categories=[])
        else:
            data = row["result"]
            detail = data["details_0"]
            result[domain] = dict(
                observed_at=at,
                status="listed",
                categories=detail["categories"],
                rank=detail.get("rank"),
                bucket=detail.get("bucket"),
                dates=data.get("meta", {}).get("dateRange"),
                sha256=row["response_sha256"],
            )
    return result


def fill(directory, domains, *, limit, keychain=False):
    """One serial Radar request per new name. Resume only with an explicit new budget."""
    if not 1 <= limit <= 1000:
        raise ValueError("expected a budget of 1 to 1000")
    if __package__:
        from .wave_report import write
    else:
        from wave_report import write
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (directory / ".lock").open("a") as lock, httpx.Client(trust_env=False) as client:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        known = cached(directory, domains)
        todo = [d for d in dict.fromkeys(domains) if d not in known][:limit]
        if not todo:
            return
        radar = ReferenceClient(client, cloudflare_token(keychain=keychain))
        for i, domain in enumerate(todo, 1):
            if (directory / "STOP").exists():
                break
            name = canonical_hostname(domain)
            row = fetch(radar, name)
            write(directory / (name + ".json"), json.dumps(row, sort_keys=True) + "\n")
            if i % 25 == 0 or i == len(todo):
                print(f"Radar: {i}/{len(todo)} records cached. Website requests: 0.", flush=True)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("plan", type=Path)
    cli.add_argument("output", type=Path)
    cli.add_argument("--keychain", action="store_true")
    cli.add_argument("--limit", type=int, default=100, choices=range(1, 101), metavar="1-100")
    args = cli.parse_args()
    targets = json.loads(args.plan.read_bytes())["targets"]
    domains = {canonical_hostname(t["domain"]) for t in targets}
    if len(domains) != len(targets):
        cli.error("expected one target per domain")
    sample = sorted(domains, key=lambda h: selection_key("radar-audit-v1", h))[: args.limit]
    with args.output.open("x") as out, httpx.Client() as client:
        radar = ReferenceClient(client, cloudflare_token(keychain=args.keychain))
        for host in sample:
            row = fetch(radar, host)
            out.write(json.dumps(row, sort_keys=True) + "\n")
            out.flush()
    print(f"Checked {len(sample)} Radar records. Website requests: 0.")


if __name__ == "__main__":
    main()
