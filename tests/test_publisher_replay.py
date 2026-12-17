"""Replay saved, complete publisher HTTP bodies. No web fallback or authentication.

With the original private data/validation captures, run
`python tests/test_publisher_replay.py` for a fresh sanitized comparison.
The public receipt and the portable synthetic controls work without those bodies.
"""

import asyncio
import hashlib
import importlib
import json
import sys
from contextlib import redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

import pytest

from web_openness.validation import compare_labels

ROOT = Path(__file__).resolve().parents[1]
REPORT = ROOT / "validation/results-2026-12-16-human-replay.json"
CAPTURES = ROOT / "data/validation"
PANELS = {
    "2026-11-30-price-markers": ["publisher-payment", "purchase-holdout", "publisher-letterharbor"],
    "2026-11-30-publisher": [],  # Two additional LetterHarbor works from the same capture.
    "2026-11-30-exhausted-meter": ["exhausted-meter-notice", "exhausted-meter-control"],
    "2026-11-30-meter-faq": ["meter-faq-2026-11-30"],
    "2026-11-30-newspaper-pair": ["newspaper-pair"],
    "ghost-editorial-pair": ["ghost-editorial-paid", "ghost-editorial-free"],
    "operator-evidence-followup": ["operator-followup-paid", "operator-followup-free"],
    "2026-11-29-work-subscription": ["work-subscription-2026-11-29"],
}


def labels() -> bytes:
    # Prefer the specific marker over the broad "detected" label for the same work.
    selected: dict[str, dict[str, Any]] = {}
    for name in PANELS:
        path = ROOT / f"validation/labels-{name}.json"
        for row in json.loads(path.read_text())["labels"]:
            if row["signal"] not in {"human.paywall_detected", "economic.subscription_required"}:
                continue
            if row["case"] == "holland-interview":  # Incomplete body; not replayable.
                continue
            selected.setdefault(row["case"], row)
    return json.dumps({"labels": list(selected.values())}, sort_keys=True).encode()


async def replay(directory: Path) -> dict[str, Any]:
    sys.path.insert(0, str(ROOT / "scripts"))
    try:
        run = importlib.import_module("replay_validation").replay
    finally:
        sys.path.pop(0)
    inputs = [CAPTURES / name / "capture.json" for names in PANELS.values() for name in names]
    expected = directory / "labels.json"
    expected.write_bytes(labels())
    output = directory / "replay"
    with redirect_stdout(sys.stderr):  # Keep stdout machine-readable.
        await run(inputs, expected, output)
    report = compare_labels(expected, output / "capture.json")
    report.update(
        live_requests=0,
        source_labels=list(PANELS),
        scope="Known complete responses only. These replays do not measure current access.",
    )
    cases = {c["id"]: c for c in json.loads((output / "capture.json").read_text())["cases"]}
    for row in report["results"]:
        case = cases[row["case"]]
        snapshot = json.loads(Path(case["snapshot"]).read_text())
        finding = snapshot["observations"][row["signal"]]
        if row["signal"] == "human.paywall_detected" and finding["value"]:
            row["markers"] = finding["value"]["markers"]
        if row["case"] == "record-article":
            row["evidence"] += (
                " The same saved HTML links the short and canonical URLs. The primary article"
                " declares isAccessibleForFree=false; price and enforcement were not tested."
            )
    return report


def test_published_regression_panel_retains_disagreements() -> None:
    report = json.loads(REPORT.read_text())
    assert report["labels_sha256"] == hashlib.sha256(labels()).hexdigest()
    assert report["mode"] == "offline_http_replay" and report["live_requests"] == 0
    assert report["case_count"] == len(report["results"]) == 18
    record = next(r for r in report["results"] if r["case"] == "record-article")
    assert record["markers"] == ["jsonld:isAccessibleForFree=false"]
    assert {r["case"] for r in report["results"] if r["result"] != "match"} == {
        "stratechery-paid-update",
        "dailymotion-teaser",
    }


@pytest.mark.skipif(
    not (CAPTURES / "newspaper-pair/capture.json").exists(), reason="private source HTML required"
)
async def test_full_publisher_responses(tmp_path: Path) -> None:
    current = await replay(tmp_path)
    previous = json.loads(REPORT.read_text())
    for report in (current, previous):
        for row in report["results"]:
            del row["snapshot_run_id"]
    assert current["results"] == previous["results"]


if __name__ == "__main__":
    with TemporaryDirectory() as tmp:
        print(json.dumps(asyncio.run(replay(Path(tmp))), indent=2))
