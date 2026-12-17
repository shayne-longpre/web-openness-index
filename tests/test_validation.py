import json
import subprocess
import sys
from pathlib import Path

import pytest

from web_openness.models import Confidence, ObservationOutcome
from web_openness.schema import load_domain_snapshot_json
from web_openness.storage import write_snapshot
from web_openness.validation import _same_json, compare_labels


@pytest.mark.parametrize(
    "value,label,match",
    [
        ({"rate": 0.0}, {"rate": 0}, True),
        ([1], [1.0], True),
        ({"count": 0}, {"count": False}, False),
        ([True], [1], False),
        ([0, 1], [1, 0], False),
        ({"count": 0}, {"rate": 0}, False),
        (0.25, 0.5, False),
    ],
)
def test_compares_json_values_not_python_coercions(
    value: object, label: object, match: bool
) -> None:
    assert _same_json(value, label) == match


@pytest.mark.parametrize("wrong", ["https://other.org", "https://example.org/paid"])
def test_cannot_score_a_different_page_under_the_same_case_id(tmp_path: Path, wrong: str) -> None:
    labels, capture = _inputs(tmp_path)
    manifest = json.loads(capture.read_text())
    manifest["cases"][0]["target"] = wrong
    capture.write_text(json.dumps(manifest))
    with pytest.raises(ValueError, match="capture target does not match snapshot"):
        compare_labels(labels, capture)


def _inputs(tmp_path: Path, outcome: str = "observed") -> tuple[Path, Path]:
    fixture = Path(__file__).parent / "fixtures/domain_snapshot_v0.3.0.json"
    snapshot = load_domain_snapshot_json(fixture.read_text())
    observation = snapshot.observations["crawler.robots_exists"]
    observation.value = True
    observation.outcome = ObservationOutcome(outcome)
    observation.confidence = Confidence.CONFIRMED if outcome == "observed" else Confidence.UNKNOWN
    path = write_snapshot(snapshot, tmp_path / "snapshots")
    capture = tmp_path / "capture.json"
    capture.write_text(
        json.dumps({"code_sha256": "fixture", "cases": [{"id": "one", "snapshot": str(path)}]})
    )
    labels = tmp_path / "labels.json"
    labels.write_text(
        json.dumps(
            {
                "labels": [
                    {
                        "case": "one",
                        "signal": "crawler.robots_exists",
                        "expected_outcome": "observed",
                        "expected_value": True,
                        "evidence": "independent fixture",
                    }
                ]
            }
        )
    )
    return labels, capture


def test_validation_distinguishes_match_mismatch_and_unavailable(tmp_path: Path) -> None:
    labels, capture = _inputs(tmp_path)
    assert compare_labels(labels, capture)["counts"] == {"match": 1}
    document = json.loads(labels.read_text())
    document["labels"][0]["expected_value"] = 1
    labels.write_text(json.dumps(document))
    assert compare_labels(labels, capture)["counts"] == {"mismatch": 1}  # True is not a count of 1.


def test_unavailable_signal_is_not_a_negative_label(tmp_path: Path) -> None:
    labels, capture = _inputs(tmp_path, "error")
    assert compare_labels(labels, capture)["counts"] == {"unavailable": 1}


@pytest.mark.parametrize(
    "declarations,expected",
    [
        ([{"source_url": "https://example.org/terms", "detail": "qualifying language"}], "match"),
        ([{"source_url": "https://example.org/terms"}], "mismatch"),
        # The right URL and the condition have to belong to the same finding.
        (
            [
                {"source_url": "https://example.org/terms"},
                {"source_url": "https://elsewhere.org/", "detail": "qualifying language"},
            ],
            "mismatch",
        ),
    ],
)
def test_positive_policy_label_requires_its_own_qualified_source(
    tmp_path: Path, declarations: list[dict[str, str]], expected: str
) -> None:
    labels, capture = _inputs(tmp_path)
    signal = "legal.scraping_restrictions"
    path = Path(json.loads(capture.read_text())["cases"][0]["snapshot"])
    snapshot = load_domain_snapshot_json(path.read_text())
    snapshot.observations[signal] = snapshot.observations["crawler.robots_exists"].model_copy(
        update={
            "value": {
                "detected": True,
                "declarations": [dict(d, rule="rule") for d in declarations],
            }
        }
    )
    path.write_text(snapshot.model_dump_json())
    label = json.loads(labels.read_text())["labels"][0]
    label.update(
        signal=signal,
        value_path=["detected"],
        policy_witness={"source_url": "https://example.org/terms", "qualified": True},
    )
    labels.write_text(json.dumps({"labels": [label]}))
    row = compare_labels(labels, capture)["results"][0]
    assert row["actual_value"] is True
    assert row["result"] == expected
    assert row["policy_witness_matched"] == (expected == "match")


def test_validation_rejects_duplicate_or_unknown_labels(tmp_path: Path) -> None:
    labels, capture = _inputs(tmp_path)
    document = json.loads(labels.read_text())
    document["labels"].append(document["labels"][0])
    labels.write_text(json.dumps(document))
    with pytest.raises(ValueError, match="duplicate"):
        compare_labels(labels, capture)
    document["labels"] = [dict(document["labels"][0], signal="unknown.signal")]
    labels.write_text(json.dumps(document))
    with pytest.raises(ValueError, match="unknown signal"):
        compare_labels(labels, capture)


def test_validation_rejects_ambiguous_primary_capture(tmp_path: Path) -> None:
    labels, capture = _inputs(tmp_path)
    document = json.loads(capture.read_text())
    document["cases"].append({"id": "one"})
    capture.write_text(json.dumps(document))
    with pytest.raises(ValueError, match="ambiguous capture"):
        compare_labels(labels, capture)


@pytest.mark.parametrize("value, index", [("yes", 0), (["yes"], -1)])
def test_validation_requires_json_array_paths(tmp_path: Path, value: object, index: int) -> None:
    labels, capture = _inputs(tmp_path)
    path = Path(json.loads(capture.read_text())["cases"][0]["snapshot"])
    snapshot = load_domain_snapshot_json(path.read_text())
    snapshot.observations["crawler.robots_exists"].value = value
    path.write_text(snapshot.model_dump_json())
    document = json.loads(labels.read_text())
    document["labels"][0].update(
        value_path=[index], expected_value=value[index] if isinstance(value, (str, list)) else None
    )
    labels.write_text(json.dumps(document))
    assert compare_labels(labels, capture)["counts"] == {"mismatch": 1}


@pytest.mark.parametrize(
    "script", ["capture_validation.py", "recheck_metadata.py", "replay_validation.py"]
)
def test_private_validation_outputs_stay_in_ignored_directory(script: str, tmp_path: Path) -> None:
    arguments = [] if script == "capture_validation.py" else ["unused-capture.json"]
    if script == "replay_validation.py":
        arguments += ["--labels", "unused-labels.json"]
    output = tmp_path / "not-ignored"
    result = subprocess.run(
        [sys.executable, f"scripts/{script}", *arguments, "--output", str(output)],
        cwd=Path(__file__).resolve().parents[1],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 2
    assert "ignored data/validation/" in result.stderr
    assert not output.exists()


def test_capture_rejects_unknown_case_before_network_or_output_creation() -> None:
    result = subprocess.run(
        [
            sys.executable,
            "scripts/capture_validation.py",
            "--case",
            "does-not-exist",
            "--output",
            "data/validation/unused-test-output",
        ],
        cwd=Path(__file__).resolve().parents[1],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 2
    assert "unknown case IDs" in result.stderr
