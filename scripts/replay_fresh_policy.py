"""Score a precommitted blind cohort only against an explicit implementation lock."""

import argparse
import asyncio
import hashlib
import json
from pathlib import Path
from typing import Any
from urllib.parse import urldefrag

try:  # Support both python -m scripts.… and direct script invocation.
    from . import replay_full_policy as baseline
except ImportError:
    import replay_full_policy as baseline  # type: ignore[no-redef]

ROOT = Path(__file__).resolve().parents[1]
COHORT_SHA256 = {
    "primary": "da2c33c745a01fa699baa73f0e7a777c82949e5e13d594c43a39edd565c65347",
    "reserve": "6496c409f6bdc7dbebf3279807679c34764c7d6a02eba7e15d7fdf2ce7869a7d",
    "final": "cbb8c7c72d376d23243ccbd264807130f4edaa7aac8bc8a12f82aa4afda73e93",
    "transfer-primary": "c6f19d4855c6cef79d95b75f5d2392ce7fed72ec6754bf3cc3be6cfaaf1879e9",
    "transfer-reserve": "b4eeb2b8d35d95aa89edbc9b001e8ac7a9855ebed0a1bdef31e5107c4a1bb9ff",
}


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def confirm_lock(panel: Path, locks: dict[str, str]) -> dict[str, Any]:
    """No scanner calls, including on a failed lock check."""
    manifest = json.loads(panel.read_bytes())
    if COHORT_SHA256.get(manifest["cohort"]) != sha(panel):
        raise ValueError("frozen labels mismatch")
    files = ROOT / "src/web_openness/probes"
    if set(locks) != set(manifest["protocol"]["collector"]):
        raise ValueError("expected an explicit lock for each policy module")
    if any(sha(files / name) != value for name, value in locks.items()):
        raise ValueError("current collector differs from the explicit lock")
    return manifest


def compare_second_reading(manifest: dict[str, Any], reading: dict[str, Any]) -> dict[str, Any]:
    """Compare coarsened presence and positive-span overlap; not expert reliability."""
    first = {f"tos/{c['id']}.txt": c for c in manifest["cases"]}
    expected = {f"tos/{d}.txt" for d in manifest["protocol"]["second_reader_ids"]}
    members = [r["member"] for r in reading["documents"]]
    if set(members) != expected or len(members) != len(expected):
        raise ValueError("second reader did not cover exactly the preregistered sources")
    outcomes = []
    for row in reading["documents"]:
        case = first[row["member"]]
        if case["sha256"] != row["source_sha256"]:
            raise ValueError("second reader saw different source bytes")
        for field in ("scraping", "ai"):
            meaning, ranges = case[field]
            binary = {
                "restriction": True,
                "qualified": True,
                "no_explicit": False,
                "different_actor": False,
                "explicit_grant": False,
            }.get(meaning)
            second = {"explicit_restriction": True, "no_explicit_restriction": False}.get(
                row[field]["classification"]
            )
            positive_overlap = None
            if binary and second:
                positive_overlap = any(
                    start <= line <= end
                    for start, end in ranges
                    for line in row[field]["evidence_lines"]
                )
            outcomes.append(
                {
                    "id": case["id"],
                    "field": field,
                    "first_meaning": meaning,
                    "second_meaning": row[field]["classification"],
                    "presence_agreement": binary == second
                    if binary is not None and second is not None
                    else None,
                    "positive_line_overlap": positive_overlap,
                }
            )
    return {"rows": outcomes, "scope": "Four prespecified cases; a second AI reader, not human."}


async def evaluate(
    archive: Path, panel: Path, locks: dict[str, str], prior_grant: Path | None
) -> dict[str, Any]:
    manifest = confirm_lock(panel, locks)
    report = await baseline.replay(archive, panel)
    if locks != report["implementation_sha256"]:
        raise ValueError("implementation changed during replay")
    report["cohort"] = manifest["cohort"]
    report["same_as_explicit_code_lock"] = True
    report["same_as_frozen_implementation_note"] = (
        "This inherited key compares with the previous benchmark implementation, "
        "not the fresh explicit code lock."
    )
    report["measurement_harness"] = {
        name: sha(ROOT / "scripts" / name)
        for name in ("replay_fresh_policy.py", "replay_full_policy.py")
    }
    if manifest["cohort"] == "primary":
        reading = ROOT / "validation/policy-second-reading.json"
        if sha(reading) != "338ad063be0b724d50c5be4290be511e22f3c39d3be9f582604fdb7a25dee139":
            raise ValueError("unexpected second reading version")
        report["second_reading"] = {
            **compare_second_reading(manifest, json.loads(reading.read_bytes())),
            "sha256": sha(reading),
        }
    checks = []
    for scope in manifest["protocol"]["supplemental_grants"]:
        if scope["field"] == "scraping":
            if prior_grant:
                checks.append(await baseline.prior_grant_control(prior_grant))
            else:
                checks.append(
                    {
                        "mode": "prior_published_control_not_rerun",
                        "prior_receipt": (
                            "validation/results-2026-11-30-full-policy-grant-control.json"
                        ),
                    }
                )
        else:
            # The linked virtual URL must not contain a fragment (HTTP never sends it).
            url = urldefrag(scope["url"]).url
            body = scope["fixture"].encode()
            obs = (await baseline.read_policy(url, body))["ai"]
            checks.append(
                {
                    "mode": "published_model_license_excerpt_not_a_website_policy",
                    "field": "ai",
                    "url": scope["url"],
                    "excerpt_sha256": baseline.digest(body),
                    "result": baseline.comparison(scope["expected"], obs, []),
                }
            )
    report["supplemental_grants_not_in_denominators"] = checks
    confirm_lock(panel, locks)
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--panel", type=Path, required=True)
    parser.add_argument("--lock-signals", required=True)
    parser.add_argument("--lock-clauses", required=True)
    parser.add_argument("--prior-plos-excerpt", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    report = asyncio.run(
        evaluate(
            args.archive,
            args.panel,
            {"policy_signals.py": args.lock_signals, "policy_clauses.py": args.lock_clauses},
            args.prior_plos_excerpt,
        )
    )
    with args.output.open("x", encoding="utf-8") as f:
        f.write(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report["summary"]))


if __name__ == "__main__":
    main()
