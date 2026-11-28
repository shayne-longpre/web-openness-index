import hashlib
import json
import re
from pathlib import Path

from web_openness.signals import SIGNAL_KEYS


def test_signal_table_covers_registry_exactly_once() -> None:
    path = Path(__file__).resolve().parents[1] / "docs" / "signals.md"
    rows = re.findall(r"^\| `([a-z_]+\.[a-z_0-9]+)` \|.*$", path.read_text(), re.MULTILINE)
    assert len(rows) == len(set(rows))
    assert set(rows) == set(SIGNAL_KEYS)


def test_ready_labels_have_scopes_and_varied_matching_evidence() -> None:
    root = Path(__file__).resolve().parents[1]
    table = (root / "docs/signals.md").read_text()
    ready = set(re.findall(r"^\| `([^`]+)` \|.*\| Ready \|$", table, re.MULTILINE))
    assert ready == {
        "human.homepage_status",
        "human.homepage_content_type",
        "metadata.canonical_url",
        "metadata.open_graph",
    }
    scope = (root / "docs/readiness-core.md").read_text()
    report = json.loads((root / "validation/results-2026-11-28-core.json").read_text())
    labels = root / "validation/labels-2026-11-28-core.json"
    assert report["labels_sha256"] == hashlib.sha256(labels.read_bytes()).hexdigest()
    assert report["counts"] == {"match": 66}
    for signal in ready:
        assert f"`{signal}`" in scope
        rows = [row for row in report["results"] if row["signal"] == signal]
        assert all(row["result"] == "match" for row in rows)
        assert len({json.dumps(row["expected_value"]) for row in rows}) >= 2
        if signal.startswith("metadata."):
            assert len({row["case"] for row in rows if row["expected_outcome"] == "observed"}) >= 2
            assert (
                len({row["case"] for row in rows if row["expected_outcome"] == "no_evidence"}) >= 2
            )
