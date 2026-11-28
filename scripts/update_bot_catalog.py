"""Prepare a catalog update from one explicit upstream revision; review its diff."""

import argparse
import json
import re
from pathlib import Path

import httpx

from web_openness.bots import CATALOG, parse_cloudflare_reference
from web_openness.config import DEFAULT_USER_AGENT


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--revision", required=True, help="full cloudflare-docs commit SHA")
    parser.add_argument("--date", required=True, help="review date, YYYY-MM-DD")
    parser.add_argument(
        "--output", type=Path, required=True, help="new proposal file; never overwrites"
    )
    args = parser.parse_args()
    if not re.fullmatch(r"[0-9a-f]{40}", args.revision):
        parser.error("use a full lowercase commit SHA")
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", args.date):
        parser.error("use a YYYY-MM-DD review date")
    url = (
        f"https://raw.githubusercontent.com/cloudflare/cloudflare-docs/{args.revision}/"
        "src/content/docs/ai-crawl-control/reference/bots.mdx"
    )
    with httpx.stream(
        "GET", url, timeout=10, headers={"User-Agent": DEFAULT_USER_AGENT}
    ) as response:
        response.raise_for_status()
        body = bytearray()
        for chunk in response.iter_bytes():
            body.extend(chunk)
            if len(body) > 500_000:
                raise ValueError("upstream document exceeded 500 KB")
    proposal = CATALOG.model_dump()
    proposal["version"] = args.date
    proposal["tokens"] = {
        **parse_cloudflare_reference(body.decode()),
        "google-extended": "policy_token",
    }
    proposal["sources"][0]["revision"] = args.revision
    proposal["sources"][0]["license_url"] = (
        f"https://github.com/cloudflare/cloudflare-docs/blob/{args.revision}/LICENSE"
    )
    # Google-Extended is a separately sourced supplement; its source date is unchanged.
    with args.output.open("x", encoding="utf-8") as handle:
        handle.write(json.dumps(proposal, indent=2, sort_keys=True) + "\n")
    print(
        f"Proposed {len(proposal['tokens'])} tokens; review the diff and license before adopting."
    )


if __name__ == "__main__":
    main()
