"""Retrieve Wikidata P856 context for review, never the URLs in those statements."""

import argparse
import json
import time
from itertools import batched
from pathlib import Path
from urllib.parse import urlsplit

import httpx

from web_openness.config import DEFAULT_USER_AGENT
from web_openness.domains import canonical_hostname

ENDPOINT = "https://query.wikidata.org/sparql"


def statements(client, hosts):
    hosts = [canonical_hostname(h) for h in hosts]
    variants = {
        f"{scheme}://{prefix}{host}{end}": host
        for host in hosts
        for scheme in ("https", "http")
        for prefix in (("",) if host.startswith("www.") or f"www.{host}" in hosts else ("", "www."))
        for end in ("", "/")
    }
    urls = " ".join(f"<{url}>" for url in sorted(variants))
    query = f"""SELECT ?entity ?url ?description WHERE {{
        VALUES ?url {{ {urls} }}
        ?entity wdt:P856 ?url ; schema:description ?description .
        FILTER(lang(?description)="en")
    }}"""
    result = client.get(ENDPOINT, params={"format": "json", "query": query})
    result.raise_for_status()
    for row in result.json()["results"]["bindings"]:
        url = row["url"]["value"]
        yield {
            "host": variants[url],
            "url": url,
            "item": urlsplit(row["entity"]["value"]).path.split("/")[-1],
            "description": row["description"]["value"],
        }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plan", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    targets = json.loads(args.plan.read_bytes())["targets"]
    hosts = [canonical_hostname(row["host"]) for row in targets]
    if len(set(hosts)) != len(hosts) or not 1 <= len(hosts) <= 1000:
        parser.error("expected 1 to 1,000 unique public hosts")
    with (
        args.output.open("x") as out,
        httpx.Client(
            headers={"User-Agent": DEFAULT_USER_AGENT}, timeout=25, follow_redirects=False
        ) as client,
    ):
        for i, batch in enumerate(batched(hosts, 18)):
            if i:
                time.sleep(5)
            rows = list(statements(client, batch))
            out.write(json.dumps({"hosts": batch, "statements": rows}) + "\n")
            out.flush()


if __name__ == "__main__":
    main()
