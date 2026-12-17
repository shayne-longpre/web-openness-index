"""Reconcile blinded readings with an existing release score. Never calls the scanner."""

import argparse
import hashlib
import json
from collections import Counter
from pathlib import Path

POSITIVE = {"qualified", "restriction"}
CONTROL = {"explicit_grant", "no_explicit", "different_actor"}


def audit(primary: Path, secondary: Path, score: Path, finalist: Path | None = None) -> dict:
    key, other, report = (json.loads(p.read_bytes()) for p in (primary, secondary, score))
    hashes = {
        k: hashlib.sha256(p.read_bytes()).hexdigest()
        for k, p in (("primary", primary), ("secondary", secondary), ("score", score))
    }
    frozen = report["same_as_frozen_implementation"] is True
    if finalist:
        choice = json.loads(finalist.read_bytes())
        frozen = (
            report.get("baseline_matches_manifest") is True
            and all(
                choice[k] == report.get(k)
                for k in ("reader", "trial_sha256", "implementation_sha256")
            )
            and all(choice[k] == hashes[k] for k in ("primary", "secondary"))
        )
        hashes["finalist"] = hashlib.sha256(finalist.read_bytes()).hexdigest()
    if report["labels_sha256"] != hashes["primary"] or not frozen:
        raise ValueError("score does not belong to the frozen reader and answer key")
    second = {d["member"]: d for d in other["documents"]}
    scored = {c["id"]: c for c in report["cases"]}
    roster = {c["id"] for c in key["cases"]}
    if not (
        len(key["cases"]) == len(roster) == len(other["documents"]) == len(report["cases"])
        and set(second) == {f"tos/{i}.txt" for i in roster}
        and set(scored) == roster
    ):
        raise ValueError("release rosters must match exactly, without duplicates")
    counts: dict[str, Counter] = {"scraping": Counter(), "ai": Counter()}
    disputes = []
    for case in key["cases"]:
        reader = second[f"tos/{case['id']}.txt"]
        if reader["sha256"] != case["sha256"]:
            raise ValueError("readers reviewed different document bytes")
        for field, tally in counts.items():
            first = case[field][0]
            result = scored[case["id"]]["fields"][field]
            if result["expected"] != first:
                raise ValueError("score has a different expected label")
            second_label = reader["fields"][field]["meaning"]
            if first != second_label:
                disputes.append(
                    dict(case=case["id"], field=field, primary=first, second=second_label)
                )
                tally["disputed"] += 1
            elif first in POSITIVE:
                tally["restrictions"] += 1
                tally["restrictions_found"] += int(result["span_supported_match"] is True)
                tally["identical_passage"] += int(bool(result.get("shared_witnesses")))
            elif first in CONTROL:
                tally["controls"] += 1
                tally["controls_matched"] += int(result["span_supported_match"] is True)
            else:
                tally["unscorable"] += 1
    return {
        "hashes": hashes,
        "unit": "One field per document. Disagreements are shown, not resolved by the scanner.",
        "counts": counts,
        "needs_adjudication": disputes,
    }


def blind_form(primary: Path, disputes: list[dict]) -> dict:
    key = json.loads(primary.read_bytes())
    disputed = {(r["case"], r["field"]) for r in disputes}
    return {
        "instructions": "Read the full archived policy. Before viewing either prior reading, "
        "enter your judgment, operative lines and the scope of any exception. Leave unresolved "
        "if the evidence does not decide. Return to the project only by agreement.",
        "source": key["source"],
        "cases": [
            {
                "member": f"tos/{c['id']}.txt",
                "sha256": c["sha256"],
                "field": field,
                "meaning": None,
                "lines": [],
                "exception": None,
            }
            for c in key["cases"]
            for field in ("ai", "scraping")
            if (c["id"], field) in disputed
        ],
    }


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    for name in ("primary", "secondary", "score", "output"):
        cli.add_argument(name, type=Path)
    cli.add_argument("--blind-form", type=Path)
    cli.add_argument("--finalist", type=Path)
    args = cli.parse_args()
    result = audit(args.primary, args.secondary, args.score, args.finalist)
    with args.output.open("x") as dest:
        dest.write(json.dumps(result, indent=2) + "\n")
    if args.blind_form:
        with args.blind_form.open("x") as dest:
            dest.write(
                json.dumps(blind_form(args.primary, result["needs_adjudication"]), indent=2) + "\n"
            )
