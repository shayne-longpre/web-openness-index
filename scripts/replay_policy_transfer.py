"""Compact transfer-panel receipts using the standard locked full-document replay."""

import argparse
import asyncio
import json
from collections import Counter
from importlib import import_module
from pathlib import Path
from typing import Any
from zipfile import ZipFile

fresh = import_module(
    f"{__package__}.replay_fresh_policy" if __package__ else "replay_fresh_policy"
)

ROOT = Path(__file__).resolve().parents[1]


async def score(
    archive: Path, panel: Path, locks: dict[str, str], prior_plos: Path | None
) -> dict[str, Any]:
    key = fresh.confirm_lock(panel, locks)
    cohort = key["cohort"]
    commitments = json.loads((ROOT / "validation/policy-transfer-commitments.json").read_bytes())
    if commitments["panels"][cohort]["manifest_sha256"] != fresh.sha(panel):
        raise ValueError("public panel commitment differs from source")
    source = await fresh.evaluate(archive, panel, locks, prior_plos)
    cases = {c["id"]: c for c in key["cases"]}
    result = {
        k: source[k]
        for k in (
            "cohort",
            "mode",
            "live_requests",
            "labels_sha256",
            "implementation_sha256",
            "same_as_explicit_code_lock",
            "archive_sha256",
            "summary",
        )
    }
    result["harness_sha256"] = {
        **source["measurement_harness"],
        Path(__file__).name: fresh.sha(Path(__file__)),
    }
    result["supplemental_grants"] = []
    for field, c in zip(
        ("scraping", "ai"), source["supplemental_grants_not_in_denominators"], strict=True
    ):
        if c["mode"] == "prior_published_control_not_rerun":
            result["supplemental_grants"].append(
                {"field": field, "result": "not_rerun", "prior_receipt": c["prior_receipt"]}
            )
        else:
            result["supplemental_grants"].append({"field": field, "result": c["result"]["result"]})
    records = []
    with ZipFile(archive) as bundle:
        for row in source["cases"]:
            case = cases[row["id"]]
            entry: dict[str, Any] = {"id": row["id"], "split": cohort, "fields": {}}
            for field, obs in row["fields"].items():
                audited = None
                strict_document = obs["whole_document_match"]
                if obs["expected"] == "restriction" and strict_document:
                    strict_document = any(not p["qualified"] for p in obs["rules"])
                if obs["expected"] == "restriction" and obs["span_supported_match"]:
                    # Historical comparison credits a qualifying rule for an unconditional
                    # label. Audit that direction too, preserving the standard denominator.
                    plain_rules = {p["id"] for p in obs["rules"] if not p["qualified"]}
                    lines = bundle.read(f"tos/{case['id']}.txt").decode().splitlines()
                    supported = set()
                    for lo, hi in case[field][1]:
                        body = "\n".join(lines[lo - 1 : hi]).encode()
                        focused = (await fresh.baseline.read_policy(case["url"], body))[field]
                        supported |= {p["id"] for p in focused["rules"] if not p["qualified"]}
                    audited = bool(plain_rules & supported)
                # Keep every raw rule and qualifier, including unscored observations.
                entry["fields"][field] = {
                    "expected": obs["expected"],
                    "outcome": obs["outcome"],
                    "result": "unexpected_qualification" if audited is False else obs["result"],
                    "rules": obs["rules"],
                    "supported_rules": obs["supported_rules"]
                    if audited is None
                    else sorted(plain_rules & supported),
                    "whole_document_match": strict_document,
                    "span_supported_match": audited
                    if audited is not None
                    else obs["span_supported_match"],
                    **(
                        {"raw_span_supported_match": obs["span_supported_match"]}
                        if audited is False
                        else {}
                    ),
                }
            records.append(entry)
    result["cases"] = records
    for field, counts in result["summary"][cohort].items():
        observations = [row["fields"][field] for row in records]
        counts["raw_span_supported_matches"] = counts["span_supported_matches"]
        counts["raw_whole_document_matches"] = counts["whole_document_matches"]
        counts["whole_document_matches"] = sum(
            o["whole_document_match"] is True for o in observations
        )
        counts["span_supported_matches"] = sum(
            o["span_supported_match"] is True for o in observations
        )
        counts["outcomes"] = dict(sorted(Counter(o["result"] for o in observations).items()))
    if cohort == "transfer-primary":
        reading = ROOT / "validation/policy-scope-second-reading.json"
        if fresh.sha(reading) != "8992e05aa446cac76aa4f9b8a961886e434b2d4305e689ac7e965b98600dbd7b":
            raise ValueError("second reading changed")
        result["second_reading"] = {
            "sha256": fresh.sha(reading),
            "rows": fresh.compare_second_reading(key, json.loads(reading.read_bytes()))["rows"],
        }
    fresh.confirm_lock(panel, locks)
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("archive", "panel", "output"):
        parser.add_argument(f"--{arg}", type=Path, required=True)
    parser.add_argument(
        "--prior-plos",
        type=Path,
        help="Optional private historical excerpt, not a cohort input; omit to mark not rerun.",
    )
    parser.add_argument("--lock-signals", required=True)
    parser.add_argument("--lock-clauses", required=True)
    args = parser.parse_args()
    locks = {"policy_signals.py": args.lock_signals, "policy_clauses.py": args.lock_clauses}
    result = asyncio.run(score(args.archive, args.panel, locks, args.prior_plos))
    with args.output.open("x", encoding="utf-8") as out:
        # Raw counts and rule identifiers retained, one line per case, no repeated text.
        rows = result.pop("cases")
        out.write(json.dumps(result, indent=2)[:-2] + ',\n  "cases": [\n')
        out.write(",\n".join("    " + json.dumps(row, separators=(",", ":")) for row in rows))
        out.write("\n  ]\n}\n")
    print(json.dumps(result["summary"]))


if __name__ == "__main__":
    main()
