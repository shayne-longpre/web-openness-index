"""The holdout machinery must reject changed sources/reader selections before scoring."""

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import replay_fresh_policy as fresh


def test_tampered_labels_fail_before_scoring(tmp_path: Path) -> None:
    target = tmp_path / "changed.json"
    target.write_text(json.dumps({"cohort": "primary", "cases": []}))
    with pytest.raises(ValueError, match="frozen labels mismatch"):
        fresh.confirm_lock(target, {})


def test_secondary_reader_comparison_preserves_scope_and_disagreement() -> None:
    case = {
        "id": "example.org",
        "sha256": "a",
        "scraping": ["qualified", [[1, 3]]],
        "ai": ["different_actor", [[4, 4]]],
    }
    manifest = {"cases": [case], "protocol": {"second_reader_ids": ["example.org"]}}
    row = {
        "member": "tos/example.org.txt",
        "source_sha256": "a",
        "scraping": {"classification": "explicit_restriction", "evidence_lines": [5]},
        "ai": {"classification": "explicit_restriction", "evidence_lines": [4]},
    }
    result = fresh.compare_second_reading(manifest, {"documents": [row]})["rows"]
    assert result[0]["presence_agreement"] and not result[0]["positive_line_overlap"]
    assert not result[1]["presence_agreement"] and result[1]["positive_line_overlap"] is None
    with pytest.raises(ValueError, match="exactly"):
        fresh.compare_second_reading(manifest, {"documents": [row, row]})
    row["source_sha256"] = "b"
    with pytest.raises(ValueError, match="different source"):
        fresh.compare_second_reading(manifest, {"documents": [row]})
