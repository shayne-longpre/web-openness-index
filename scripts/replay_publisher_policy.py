"""Compare dated policy clauses through the production probes, with no network access."""

import argparse
import asyncio
import hashlib
import json
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import httpx

from web_openness.config import ScanConfig
from web_openness.pipeline import Scanner
from web_openness.probes import HomepageProbe, PolicySignalsProbe, RobotsProbe

ROOT = Path(__file__).resolve().parents[1]
LABELS = ROOT / "validation/publisher-policy-replay.json"
KEYS = {"scraping": "legal.scraping_restrictions", "ai": "legal.ai_restrictions"}


async def compare(inputs: Path, labels: Path = LABELS) -> dict[str, Any]:
    records = []
    for case in json.loads(labels.read_text())["cases"]:
        target = case["source"]
        if "capture" in case:
            row = next(
                row
                for row in json.loads((ROOT / case["capture"]).read_text())
                if row["requested_url"] == target
            )
            if row["error"] or row["truncated"] or row["status"] != 200:
                raise ValueError(f"incomplete captured body: {target}")
            body = row["text"].encode()
        else:
            body = (inputs / (case["id"] + ".html")).read_bytes()
        if hashlib.sha256(body).hexdigest() != case["body_sha256"]:
            raise ValueError(f"body mismatch: {case['id']}")
        # Test the text, not original robots rules, link discovery or live accessibility.
        robots = f"https://{urlsplit(target).netloc}/robots.txt"
        expected_urls = [robots, target]
        attempted: list[str] = []

        def respond(
            request: httpx.Request,
            expected_urls: list[str] = expected_urls,
            attempted: list[str] = attempted,
            body: bytes = body,
        ) -> httpx.Response:
            attempted.append(str(request.url))
            if str(request.url) == expected_urls[0]:
                return httpx.Response(200, text="User-agent: *\nAllow: /\n")
            if str(request.url) == expected_urls[1]:
                return httpx.Response(200, headers={"content-type": "text/html"}, content=body)
            raise AssertionError(f"unexpected mock request: {request.url}")

        snapshot = await Scanner(
            ScanConfig(
                page_mode=True,
                request_budget=2,
                request_delay_seconds=0,
                transient_retry_limit=0,
                politeness_db_path=None,
            ),
            probes=(RobotsProbe(), HomepageProbe(), PolicySignalsProbe()),
            transport=httpx.MockTransport(respond),
        ).scan(target)
        if attempted != expected_urls or snapshot.errors:
            raise ValueError(f"invalid replay: {case['id']}, {attempted}, {snapshot.errors}")
        results = {}
        for key, meaning in case["expect"].items():
            if meaning not in {
                "qualified_restriction",
                "restriction",
                "positive_permission",
                "different_actor_and_material",
                "not_stated_in_extract",
                "not_comparable",
            }:
                raise ValueError(f"unknown reference meaning: {meaning}")
            observed = snapshot.observations[KEYS[key]]
            declarations = (observed.value or {}).get("declarations", [])
            if declarations and {d["source_url"] for d in declarations} != {target}:
                raise ValueError(f"declaration not attributed to selected document: {target}")
            qualified = any(
                "qualifying language" in item.get("detail", "") for item in declarations
            )
            # No permission prediction exists. These negative expectations check only abstention.
            match: bool | None
            if meaning == "not_comparable":
                match = None
            elif meaning in {"qualified_restriction", "restriction"}:
                match = observed.outcome == "observed" and (
                    meaning != "qualified_restriction" or qualified
                )
            else:
                match = observed.outcome == "no_evidence" and observed.value is None
            results[key] = {
                "label": meaning,
                "outcome": observed.outcome,
                "qualified": qualified,
                "rules": [item["rule"] for item in declarations],
                "match": match,
            }
        records.append({"id": case["id"], "reference": case["reference"], "results": results})
    return {
        "mode": "offline_text_only_two_mock_gets_per_input",
        "live_requests": 0,
        "labels_sha256": hashlib.sha256(labels.read_bytes()).hexdigest(),
        "probe_sha256": hashlib.sha256(
            (ROOT / "src/web_openness/probes/policy_signals.py").read_bytes()
        ).hexdigest(),
        "structural_rules_sha256": hashlib.sha256(
            (ROOT / "src/web_openness/probes/policy_clauses.py").read_bytes()
        ).hexdigest(),
        "cases": records,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--inputs", type=Path, default=ROOT / "data/validation/publisher-policy-clause-inputs"
    )
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--labels", type=Path, default=LABELS)
    args = parser.parse_args()
    report = asyncio.run(compare(args.inputs, args.labels))
    with args.output.open("x", encoding="utf-8") as handle:
        handle.write(json.dumps(report, indent=2) + "\n")
