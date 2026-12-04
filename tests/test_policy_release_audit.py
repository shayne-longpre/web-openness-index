import hashlib
import importlib
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def test_disagreement_is_not_a_scored_negative_and_unmatched_bytes_are_rejected(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.syspath_prepend(str(ROOT / "scripts"))
    audit = importlib.import_module("audit_policy_release").audit
    primary, second, score = (tmp_path / s for s in ("primary", "second", "score"))
    case = {"id": "x", "sha256": "test", "ai": ["qualified", []], "scraping": ["no_explicit", []]}
    primary.write_text(json.dumps({"cases": [case]}))
    doc = {
        "member": "tos/x.txt",
        "sha256": "test",
        "fields": {"ai": {"meaning": "restriction"}, "scraping": {"meaning": "no_explicit"}},
    }
    second.write_text(json.dumps({"documents": [doc]}))
    score.write_text(
        json.dumps(
            {
                "labels_sha256": hashlib.sha256(primary.read_bytes()).hexdigest(),
                "same_as_frozen_implementation": True,
                "cases": [
                    {
                        "id": "x",
                        "fields": {
                            f: {"expected": case[f][0], "span_supported_match": True}
                            for f in ("ai", "scraping")
                        },
                    }
                ],
            }
        )
    )
    result = audit(primary, second, score)
    assert result["counts"]["ai"] == {"disputed": 1}
    assert result["counts"]["scraping"] == {"controls": 1, "controls_matched": 1}
    assert result["needs_adjudication"] == [
        {"case": "x", "field": "ai", "primary": "qualified", "second": "restriction"}
    ]
    second.write_text(json.dumps({"documents": [dict(doc, sha256="other")]}))
    with pytest.raises(ValueError, match="different document bytes"):
        audit(primary, second, score)
