"""Audit a reproducible subset of a frozen study using Radar only, never the websites."""

import argparse
import json
from datetime import UTC, datetime
from pathlib import Path

import httpx
from refresh_catalogs import cloudflare_token

from web_openness.catalogs import ReferenceClient
from web_openness.domains import canonical_hostname
from web_openness.frame import selection_key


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
            try:
                row = radar.domain(host)
            except httpx.HTTPStatusError as exc:
                if exc.response.status_code != 404:
                    raise
                row = {"domain": host, "status": 404}
            row["retrieved_at"] = datetime.now(UTC).isoformat()
            out.write(json.dumps(row, sort_keys=True) + "\n")
            out.flush()
    print(f"Checked {len(sample)} Radar records. Website requests: 0.")


if __name__ == "__main__":
    main()
