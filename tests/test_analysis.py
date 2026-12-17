import csv
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from web_openness.analysis import export_analysis
from web_openness.models import Confidence, DomainSnapshot, Observation, ObservationOutcome
from web_openness.signals import SIGNAL_KEYS
from web_openness.storage import write_snapshot


def _snapshot(domain: str, run_id: str, completed_at: datetime, value: bool) -> DomainSnapshot:
    return DomainSnapshot(
        run_id=run_id,
        domain=domain,
        origin=f"https://{domain}",
        started_at=completed_at - timedelta(seconds=1),
        completed_at=completed_at,
        collector_version="test",
        request_count=2,
        observations={
            "crawler.robots_exists": Observation(
                value=value,
                outcome=ObservationOutcome.OBSERVED,
                confidence=Confidence.CONFIRMED,
                confidence_score=1.0,
                method="fixture",
            ),
            "browser.navigation": Observation(
                value=None,
                outcome=ObservationOutcome.SKIPPED,
                confidence=Confidence.UNKNOWN,
                confidence_score=0.0,
                method="disabled",
            ),
        },
        requests=[],
    )


def test_analysis_export_writes_long_form_and_longitudinal_outputs(tmp_path: Path) -> None:
    snapshots = tmp_path / "snapshots"
    base = datetime(2026, 1, 1, tzinfo=UTC)
    write_snapshot(_snapshot("example.org", "run-1", base, False), snapshots)
    write_snapshot(_snapshot("example.org", "run-2", base + timedelta(days=1), True), snapshots)
    write_snapshot(_snapshot("example.net", "run-3", base, False), snapshots)

    exported = export_analysis(snapshots, tmp_path / "analysis")
    with exported.runs_path.open(newline="", encoding="utf-8") as handle:
        runs = list(csv.DictReader(handle))
    with exported.observations_path.open(newline="", encoding="utf-8") as handle:
        observations = list(csv.DictReader(handle))
    with exported.changes_path.open(newline="", encoding="utf-8") as handle:
        changes = list(csv.DictReader(handle))
    summary = json.loads(exported.summary_path.read_text(encoding="utf-8"))

    assert len(runs) == 3
    assert len(observations) == 3 * len(SIGNAL_KEYS)
    assert runs[0]["http_requests"] == "2"
    robots_change = next(row for row in changes if row["signal"] == "crawler.robots_exists")
    assert robots_change["changed"] == "True"
    assert summary["snapshot_count"] == 3
    assert summary["domain_count"] == 2
    assert summary["outcomes"] == {
        "observed": 3,
        "skipped": 3,
        "not_recorded": 3 * (len(SIGNAL_KEYS) - 2),
    }
    assert runs[0]["not_recorded"] == str(len(SIGNAL_KEYS) - 2)


def test_analysis_reports_signals_that_disappear_between_scans(tmp_path: Path) -> None:
    snapshots = tmp_path / "snapshots"
    base = datetime(2026, 1, 1, tzinfo=UTC)
    first = _snapshot("example.org", "before", base, True)
    second = _snapshot("example.org", "after", base + timedelta(days=1), True)
    del second.observations["crawler.robots_exists"]
    write_snapshot(first, snapshots)
    write_snapshot(second, snapshots)
    exported = export_analysis(snapshots, tmp_path / "analysis")
    with exported.changes_path.open(newline="", encoding="utf-8") as handle:
        changes = list(csv.DictReader(handle))
    change = next(row for row in changes if row["signal"] == "crawler.robots_exists")
    assert change["previous_outcome"] == "observed"
    assert change["current_outcome"] == "not_recorded"
    assert change["changed"] == "True"


def test_analysis_export_rejects_non_snapshot_json(tmp_path: Path) -> None:
    snapshots = tmp_path / "snapshots"
    snapshots.mkdir()
    (snapshots / "bad.json").write_text('{"not": "a snapshot"}\n', encoding="utf-8")

    try:
        export_analysis(snapshots, tmp_path / "analysis")
    except ValueError as exc:
        assert "invalid snapshot" in str(exc)
    else:
        raise AssertionError("invalid snapshot was accepted")


def test_public_export_sanitizes_nested_values_and_change_tables(tmp_path: Path) -> None:
    snapshots = tmp_path / "snapshots"
    base = datetime(2026, 1, 1, tzinfo=UTC)
    for index, secret in enumerate(("FIRSTSECRET", "SECONDSECRET")):
        snapshot = _snapshot("example.org", f"privacy-{index}", base + timedelta(days=index), True)
        snapshot.target_url = "https://example.org/article?key=TARGETSECRET#FRAGMENTSECRET"
        value = snapshot.observations["crawler.robots_exists"].model_copy(deep=True)
        value.value = {"links": [f"https://name:PASSWORD@example.org/feed?key={secret}#fragment"]}
        value.method = "source https://example.org/?key=METHODSECRET"
        snapshot.observations["metadata.feeds"] = value
        write_snapshot(snapshot, snapshots)
    public = export_analysis(snapshots, tmp_path / "public")
    text = "".join(path.read_text() for path in (tmp_path / "public").iterdir())
    assert "SECRET" not in text and "PASSWORD" not in text
    with public.changes_path.open() as handle:
        feed_change = next(
            row for row in csv.DictReader(handle) if row["signal"] == "metadata.feeds"
        )
        assert feed_change["changed"] == "False"  # Query-only changes are intentionally hidden.
    private = export_analysis(snapshots, tmp_path / "private", public=False)
    assert "FIRSTSECRET" in private.observations_path.read_text()
    assert any("FIRSTSECRET" in path.read_text() for path in snapshots.rglob("*.json"))


def test_changes_do_not_compare_different_pages_on_one_domain(tmp_path: Path) -> None:
    base = datetime(2026, 1, 1, tzinfo=UTC)
    for index, page in enumerate(("/free", "/paid")):
        snapshot = _snapshot(
            "example.org", f"page-{index}", base + timedelta(days=index), bool(index)
        )
        snapshot.target_url = f"https://example.org{page}"
        write_snapshot(snapshot, tmp_path / "snapshots")
    exported = export_analysis(tmp_path / "snapshots", tmp_path / "analysis")
    with exported.changes_path.open() as handle:
        assert list(csv.DictReader(handle)) == []


def test_export_does_not_double_count_copied_snapshots_or_fall_back_to_all(tmp_path: Path) -> None:
    snap = _snapshot("example.org", "same-run", datetime.now(UTC), True)
    write_snapshot(snap, tmp_path / "a")
    write_snapshot(snap, tmp_path / "b")
    with pytest.raises(ValueError, match="duplicate snapshot"):
        export_analysis(tmp_path, tmp_path / "out")
    with pytest.raises(ValueError, match="cannot be blank"):
        export_analysis(tmp_path, tmp_path / "out", state_path=tmp_path / "db", batch_run_id="")
