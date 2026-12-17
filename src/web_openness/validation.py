"""Compare independently recorded labels with saved collector results, offline."""

import hashlib
import json
from collections import Counter
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, StrictInt

from web_openness.pipeline import page_target
from web_openness.schema import load_domain_snapshot_json
from web_openness.signals import SIGNAL_KEYS


def collector_fingerprint() -> str:
    package = Path(__file__).resolve().parent
    return hashlib.sha256(
        b"".join(
            path.relative_to(package.parent).as_posix().encode() + b"\0" + path.read_bytes()
            for path in sorted(package.rglob("*"))
            if path.suffix in {".py", ".json"}
        )
    ).hexdigest()


class PolicyWitness(BaseModel):
    """A positive must cite this document and preserve its permission condition."""

    model_config = ConfigDict(extra="forbid")
    source_url: str
    qualified: bool
    sentence_sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    passage_sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")

    def matches(self, value: Any) -> bool:
        items = value.get("declarations") if isinstance(value, dict) else None
        return isinstance(items, list) and any(
            isinstance(item, dict)
            and item.get("source_url") == self.source_url
            and bool(item.get("rule"))
            and ("qualifying language" in str(item.get("detail", ""))) == self.qualified
            and (
                self.sentence_sha256 is None or item.get("sentence_sha256") == self.sentence_sha256
            )
            and (self.passage_sha256 is None or item.get("passage_sha256") == self.passage_sha256)
            for item in items
        )


class Label(BaseModel):
    model_config = ConfigDict(extra="forbid")
    case: str
    signal: str
    expected_outcome: Literal["observed", "no_evidence", "skipped", "error"]
    expected_value: Any
    value_path: list[str | StrictInt] = Field(default_factory=list)
    evidence: str
    policy_witness: PolicyWitness | None = None


def _same_json(left: Any, right: Any) -> bool:
    """JSON has one number type; booleans are not numbers (even inside containers)."""
    if type(left) is not type(right):
        return type(left) in (int, float) and type(right) in (int, float) and left == right
    if isinstance(left, dict):
        return left.keys() == right.keys() and all(_same_json(v, right[k]) for k, v in left.items())
    if isinstance(left, list):
        return len(left) == len(right) and all(
            _same_json(a, b) for a, b in zip(left, right, strict=True)
        )
    return bool(left == right)


def compare_labels(
    labels_path: Path, capture_path: Path, *, others: tuple[Path, ...] = ()
) -> dict[str, Any]:
    raw_labels = labels_path.read_bytes()
    labels = [Label.model_validate(item) for item in json.loads(raw_labels)["labels"]]
    if not labels:
        raise ValueError("validation requires at least one label")
    capture = json.loads(capture_path.read_text())
    cases: dict[str, Any] = {}
    revisions = {}
    for other in (capture, *(json.loads(path.read_bytes()) for path in others)):
        for case in other["cases"]:
            if case["id"] in cases:
                raise ValueError(f"ambiguous capture case: {case['id']}")
            cases[case["id"]] = case
            revisions[case["id"]] = other.get("code_sha256")
    snapshots = {
        name: load_domain_snapshot_json(Path(case["snapshot"]).read_text())
        for name, case in cases.items()
        if case.get("snapshot")
    }
    for name, recorded in snapshots.items():
        target = cases[name].get("target")
        if target and page_target(target) != page_target(recorded.target_url or recorded.origin):
            raise ValueError(f"capture target does not match snapshot: {name}")
    results = []
    seen = set()
    for label in labels:
        if label.signal not in SIGNAL_KEYS:
            raise ValueError(f"unknown signal in validation label: {label.signal}")
        identity = (label.case, label.signal, tuple(label.value_path))
        if identity in seen:
            raise ValueError(f"duplicate validation label: {identity}")
        seen.add(identity)
        if label.case not in cases:
            raise ValueError(f"label refers to uncaptured case: {label.case}")
        snapshot = snapshots.get(label.case)
        observation = snapshot.observations.get(label.signal) if snapshot else None
        outcome = observation.outcome.value if observation else "not_recorded"
        value: Any = observation.value if observation else None
        witness = label.policy_witness
        witness_match = witness.matches(value) if witness is not None else None
        path_present = True
        for component in label.value_path:
            valid = (
                isinstance(value, dict) and component in value
                if isinstance(component, str)
                else isinstance(value, list) and 0 <= component < len(value)
            )
            if not valid:
                path_present = False
                value = None
                break
            value = value[component]
        if outcome in {"skipped", "error", "not_recorded"} and outcome != label.expected_outcome:
            status = "unavailable"
        else:
            status = (
                "match"
                if (
                    path_present
                    and outcome == label.expected_outcome
                    and _same_json(value, label.expected_value)
                    and witness_match is not False
                )
                else "mismatch"
            )
        results.append(
            {
                **label.model_dump(exclude={"policy_witness"}),
                **(
                    {
                        "policy_witness": witness.model_dump(exclude_none=True),
                        "policy_witness_matched": witness_match,
                    }
                    if witness is not None
                    else {}
                ),
                "actual_outcome": outcome,
                "actual_value": value,
                "result": status,
                "snapshot_run_id": snapshot.run_id if snapshot else None,
            }
        )
    if others:
        for row in results:
            row["capture_code_sha256"] = revisions[row["case"]]
    return {
        "labels_sha256": hashlib.sha256(raw_labels).hexdigest(),
        "capture_code_sha256": capture.get("code_sha256") if not others else None,
        "mode": "combined_snapshots" if others else capture.get("mode", "live_capture"),
        "counts": dict(Counter(row["result"] for row in results)),
        "signal_count": len({label.signal for label in labels}),
        "case_count": len({label.case for label in labels}),
        "results": results,
    }
