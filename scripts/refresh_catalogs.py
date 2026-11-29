"""Refresh reference snapshots explicitly; never crawl the listed websites."""

import argparse
import csv
import json
import os
import subprocess
from pathlib import Path
from typing import Any

import httpx

from web_openness.catalogs import ReferenceClient


def cloudflare_token(*, keychain: bool) -> str:
    token = os.environ.get("CLOUDFLARE_API_TOKEN", "").strip()
    if not token and keychain:
        result = subprocess.run(
            [
                "/usr/bin/security",
                "find-generic-password",
                "-a",
                "web-openness-index",
                "-s",
                "web-openness-index.cloudflare",
                "-w",
            ],
            capture_output=True,
            text=True,
            check=True,
        )
        token = result.stdout.strip()
    if not token or "\n" in token:
        raise ValueError("set CLOUDFLARE_API_TOKEN or use --keychain on macOS")
    return token


def write_frame(manifest: dict[str, Any], output: Path) -> None:
    """Write a reviewable frame and source annotations; never guess research sectors."""
    output.mkdir(parents=True, exist_ok=False)
    (output / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    annotations = {item["domain"]: item["result"]["details_0"] for item in manifest["cloudflare"]}
    with (output / "frame.csv").open("x", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(
            (
                "domain",
                "source",
                "sector",
                "geography",
                "popularity_band",
                "eligible",
                "exclusion_reason",
            )
        )
        for row in manifest["rows"]:
            band = (
                "head"
                if row["rank"] <= 1000
                else "middle"
                if row["rank"] <= 100000
                else "long_tail"
            )
            writer.writerow(
                (
                    row["domain"],
                    f"tranco:{manifest['list_id']}",
                    "unassigned",
                    "global_or_unassigned",
                    band,
                    "false",
                    "sector_not_reviewed",
                )
            )
    with (output / "categories.csv").open("x", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(
            (
                "domain",
                "tranco_rank",
                "lookup_status",
                "cloudflare_categories",
                "cloudflare_rank",
                "cloudflare_bucket",
            )
        )
        for row in manifest["rows"]:
            details = annotations.get(row["domain"], {})
            writer.writerow(
                (
                    row["domain"],
                    row["rank"],
                    "checked" if row["domain"] in annotations else "not_requested",
                    "; ".join(item["name"] for item in details.get("categories", [])),
                    details.get("rank"),
                    details.get("bucket"),
                )
            )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--keychain", action="store_true", help="read the project's macOS item")
    commands = parser.add_subparsers(dest="command", required=True)
    bots = commands.add_parser("bots", help="propose a new Cloudflare directory snapshot")
    bots.add_argument("--output", type=Path, required=True, help="new JSON file; never overwrites")
    frame = commands.add_parser(
        "frame", help="download one pinned Tranco list and annotate a prefix"
    )
    frame.add_argument("--list-id", required=True)
    frame.add_argument("--limit", type=int, default=10, help="domains retained (default 10)")
    frame.add_argument("--categories", type=int, default=0, help="Radar lookups, at most 100")
    frame.add_argument("--output", type=Path, required=True, help="new output directory")
    args = parser.parse_args()
    if args.output.exists():
        parser.error("output already exists; choose a new dated path")
    if args.command == "frame" and not 0 <= args.categories <= min(args.limit, 100):
        parser.error("categories must be between 0 and min(limit, 100)")
    needs_token = args.command == "bots" or args.categories > 0
    token = cloudflare_token(keychain=args.keychain) if needs_token else ""
    with httpx.Client() as client:
        source = ReferenceClient(client, token)
        if args.command == "bots":
            directory = source.bots()
            with args.output.open("x", encoding="utf-8") as handle:
                handle.write(directory.model_dump_json(indent=2) + "\n")
            print(
                f"Saved {len(directory.bots)} bots; "
                f"{len(directory.token_index())} literal token candidates."
            )
        else:
            manifest = source.tranco(args.list_id, limit=args.limit)
            manifest["cloudflare"] = [
                source.domain(row["domain"]) for row in manifest["rows"][: args.categories]
            ]
            manifest["requests"] = source.requests
            write_frame(manifest, args.output)
            print(
                f"Saved {len(manifest['rows'])} domains; {args.categories} category lookups. "
                "Review frame.csv before selection."
            )
        print(f"Reference requests: {source.requests}; website requests: 0.")


if __name__ == "__main__":
    main()
