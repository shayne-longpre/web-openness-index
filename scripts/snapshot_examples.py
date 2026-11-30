"""Export safe, compact field readings from selected saved scans, without network access."""

import argparse
import json
from pathlib import Path


def reading(key: str, value: object) -> str | bool | int | float | None:
    if value is None or isinstance(value, (bool, int, float)):
        return value
    # Lists, header maps, hostnames, identifiers and URLs need not be published verbatim.
    if isinstance(value, list):
        return f"{len(value)} items"
    if isinstance(value, dict):
        if value and all(isinstance(flag, bool) for flag in value.values()):
            return f"{sum(value.values())} yes / {len(value) - sum(value.values())} no"
        return f"{len(value)} entries"
    if key in {
        "network.tls_version",
        "network.http_version",
        "human.http_access_disposition",
        "metadata.html_language",
        "metadata.sitemap_document_type",
    } and isinstance(value, str):
        return value[:50]
    return "Value recorded"


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("manifest", type=Path)
    cli.add_argument("--case", action="append", required=True)
    cli.add_argument("--output", type=Path, required=True)
    args = cli.parse_args()
    examples = []
    for case in json.loads(args.manifest.read_text())["cases"]:
        if case["id"] not in args.case:
            continue
        snap = json.loads(Path(case["snapshot"]).read_text())
        examples.append(
            dict(
                site=snap["domain"],
                url=snap["target_url"],
                run=snap["run_id"],
                date=snap["started_at"],
                fields={
                    key: [item["outcome"], reading(key, item["value"])]
                    for key, item in snap["observations"].items()
                },
            )
        )
    if len(examples) != len(args.case):
        raise ValueError("each case must be present once")
    with args.output.open("x") as out:
        out.write(json.dumps(examples, indent=2) + "\n")
