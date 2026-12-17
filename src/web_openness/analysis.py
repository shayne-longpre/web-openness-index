import csv
import json
import os
import tempfile
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from web_openness.accounting import batch_jobs
from web_openness.models import DomainSnapshot, ObservationOutcome
from web_openness.privacy import public_value
from web_openness.schema import load_domain_snapshot_json
from web_openness.signals import SIGNAL_KEYS


@dataclass(frozen=True, slots=True)
class AnalysisExport:
    runs_path: Path
    observations_path: Path
    changes_path: Path
    summary_path: Path
    jobs_path: Path | None = None


def export_analysis(
    snapshot_root: Path,
    output_root: Path,
    *,
    public: bool = True,
    state_path: Path | None = None,
    batch_run_id: str | None = None,
) -> AnalysisExport:
    """Validate snapshots and export small, analysis-ready tables."""

    if (state_path is None) != (batch_run_id is None):
        raise ValueError("state_path and batch_run_id must be supplied together")
    if batch_run_id is not None and not batch_run_id.strip():
        raise ValueError("batch_run_id cannot be blank")
    jobs = batch_jobs(state_path, batch_run_id) if state_path and batch_run_id else []
    if state_path is not None and not jobs:
        raise ValueError("selected batch has no jobs")
    snapshots = _load_snapshots(snapshot_root)
    by_run = {}
    for job in jobs:
        if job["snapshot_path"]:
            key_id = Path(job["snapshot_path"]).stem
            if key_id in by_run:
                raise ValueError(f"multiple jobs refer to snapshot {key_id}")
            by_run[key_id] = job
    if jobs:
        snapshots = [snapshot for snapshot in snapshots if snapshot.run_id in by_run]
    if len({s.run_id for s in snapshots}) != len(snapshots):
        raise ValueError("duplicate snapshot run_id in export population")
    if not snapshots and not jobs:
        raise ValueError(f"no valid snapshot JSON files found under {snapshot_root}")
    output_root.mkdir(parents=True, exist_ok=True)

    runs_path = output_root / "runs.csv"
    observations_path = output_root / "observations.csv"
    changes_path = output_root / "changes.csv"
    summary_path = output_root / "summary.json"
    jobs_path = output_root / "jobs.csv" if jobs else None

    outcome_counts: Counter[str] = Counter()
    key_outcomes: dict[str, Counter[str]] = defaultdict(Counter)
    run_rows: list[dict[str, object]] = []
    observation_rows: list[dict[str, object]] = []
    for snapshot in snapshots:
        missing_keys = set(SIGNAL_KEYS) - snapshot.observations.keys()
        run_outcomes = Counter(
            observation.outcome.value for observation in snapshot.observations.values()
        )
        browser_network = snapshot.observations.get("browser.network_summary")
        browser_requests = 0
        if browser_network is not None and isinstance(browser_network.value, dict):
            raw_requests = browser_network.value.get("requests")
            if isinstance(raw_requests, int):
                browser_requests = raw_requests
        run_rows.append(
            {
                "run_id": snapshot.run_id,
                "domain": snapshot.domain,
                "origin": snapshot.origin,
                "target_url": snapshot.target_url or f"{snapshot.origin}/",
                "started_at": snapshot.started_at.isoformat(),
                "completed_at": snapshot.completed_at.isoformat(),
                "collector_version": snapshot.collector_version,
                "http_requests": snapshot.request_count,
                "browser_requests": browser_requests,
                "observed": run_outcomes[ObservationOutcome.OBSERVED.value],
                "no_evidence": run_outcomes[ObservationOutcome.NO_EVIDENCE.value],
                "skipped": run_outcomes[ObservationOutcome.SKIPPED.value],
                "errors": run_outcomes[ObservationOutcome.ERROR.value],
                "probe_errors": len(snapshot.errors),
                "not_recorded": len(missing_keys),
            }
        )
        for key in sorted(set(SIGNAL_KEYS) | snapshot.observations.keys()):
            observation = snapshot.observations.get(key)
            outcome = observation.outcome.value if observation is not None else "not_recorded"
            outcome_counts[outcome] += 1
            key_outcomes[key][outcome] += 1
            observation_rows.append(
                {
                    "run_id": snapshot.run_id,
                    "job_id": by_run.get(snapshot.run_id, {}).get("job_id"),
                    "domain": snapshot.domain,
                    "completed_at": snapshot.completed_at.isoformat(),
                    "signal": key,
                    "outcome": outcome,
                    "confidence": observation.confidence.value if observation else "unknown",
                    "confidence_score": observation.confidence_score if observation else None,
                    "value_json": _json_value(
                        public_value(observation.value)
                        if public and observation
                        else observation.value
                        if observation
                        else None
                    ),
                    "method": public_value(observation.method)
                    if public and observation
                    else observation.method
                    if observation
                    else "key absent from snapshot",
                    "evidence_count": len(observation.evidence) if observation else 0,
                }
            )

    present_ids = {snapshot.run_id for snapshot in snapshots}
    job_rows = []
    for job in jobs:
        snapshot_id = Path(job["snapshot_path"]).stem if job["snapshot_path"] else None
        present = snapshot_id in present_ids
        job_rows.append({**job, "snapshot_present": present, "snapshot_run_id": snapshot_id})
        if not present:
            if job["attempts"] > 0:
                job_rows[-1]["request_count"] = None  # Failure may have followed partial traffic.
            for key in SIGNAL_KEYS:
                outcome_counts["not_recorded"] += 1
                key_outcomes[key]["not_recorded"] += 1
                observation_rows.append(
                    {
                        "run_id": None,
                        "job_id": job["job_id"],
                        "domain": job["target"],
                        "completed_at": None,
                        "signal": key,
                        "outcome": "not_recorded",
                        "confidence": "unknown",
                        "confidence_score": None,
                        "value_json": "null",
                        "method": f"no snapshot: job {job['status']}",
                        "evidence_count": 0,
                    }
                )
    if public:
        run_rows = public_value(run_rows)
        job_rows = public_value(job_rows)
        for row in job_rows:
            row.pop("snapshot_path", None)
        for row in observation_rows:
            row["domain"] = public_value(row["domain"])
    change_rows = _longitudinal_changes(snapshots, public=public)
    if jobs_path is not None:
        _write_csv(jobs_path, job_rows)
    _write_csv(
        runs_path,
        run_rows,
        fieldnames=tuple(run_rows[0])
        if run_rows
        else (
            "run_id",
            "domain",
            "origin",
            "target_url",
            "started_at",
            "completed_at",
            "collector_version",
            "http_requests",
            "browser_requests",
            "observed",
            "no_evidence",
            "skipped",
            "errors",
            "probe_errors",
            "not_recorded",
        ),
    )
    _write_csv(observations_path, observation_rows)
    _write_csv(
        changes_path,
        change_rows,
        fieldnames=(
            "domain",
            "target_url",
            "signal",
            "previous_run_id",
            "current_run_id",
            "previous_completed_at",
            "current_completed_at",
            "previous_outcome",
            "current_outcome",
            "previous_value_json",
            "current_value_json",
            "changed",
        ),
    )

    changed = sum(row["changed"] is True for row in change_rows)
    summary = {
        "export_mode": "public_url_sanitized" if public else "private",
        "population": "batch_jobs" if jobs else "stored_snapshots_only",
        "job_count": len(jobs) if jobs else None,
        "job_statuses": dict(Counter(job["status"] for job in jobs)),
        "jobs_without_snapshot": sum(not row["snapshot_present"] for row in job_rows),
        "http_request_counts_unknown_jobs": sum(row["request_count"] is None for row in job_rows),
        "snapshot_count": len(snapshots),
        "domain_count": len({snapshot.domain for snapshot in snapshots}),
        "signal_count": len(key_outcomes),
        "outcomes": dict(sorted(outcome_counts.items())),
        "signal_outcomes": {
            key: dict(sorted(counts.items())) for key, counts in sorted(key_outcomes.items())
        },
        "longitudinal": {
            "comparison_count": len(change_rows),
            "changed_count": changed,
            "unchanged_count": len(change_rows) - changed,
        },
    }
    _write_text(summary_path, f"{json.dumps(summary, indent=2, sort_keys=True)}\n")
    return AnalysisExport(runs_path, observations_path, changes_path, summary_path, jobs_path)


def _load_snapshots(root: Path) -> list[DomainSnapshot]:
    snapshots: list[DomainSnapshot] = []
    for path in sorted(root.rglob("*.json")):
        try:
            snapshots.append(load_domain_snapshot_json(path.read_text(encoding="utf-8")))
        except Exception as exc:
            raise ValueError(f"invalid snapshot {path}: {exc}") from exc
    return sorted(
        snapshots, key=lambda snapshot: (snapshot.domain, snapshot.completed_at, snapshot.run_id)
    )


def _longitudinal_changes(
    snapshots: list[DomainSnapshot], *, public: bool = True
) -> list[dict[str, object]]:
    by_domain: dict[tuple[str, str], list[DomainSnapshot]] = defaultdict(list)
    for snapshot in snapshots:
        by_domain[(snapshot.domain, snapshot.target_url or f"{snapshot.origin}/")].append(snapshot)

    rows: list[dict[str, object]] = []
    for (domain, target_url), domain_snapshots in sorted(by_domain.items()):
        if len(domain_snapshots) < 2:
            continue
        previous, current = domain_snapshots[-2:]
        for signal in sorted(previous.observations.keys() | current.observations.keys()):
            old = previous.observations.get(signal)
            new = current.observations.get(signal)
            old_raw, new_raw = (old.value if old else None), (new.value if new else None)
            old_value = _json_value(public_value(old_raw) if public else old_raw)
            new_value = _json_value(public_value(new_raw) if public else new_raw)
            old_outcome = old.outcome.value if old else "not_recorded"
            new_outcome = new.outcome.value if new else "not_recorded"
            rows.append(
                {
                    "domain": domain,
                    "target_url": public_value(target_url) if public else target_url,
                    "signal": signal,
                    "previous_run_id": previous.run_id,
                    "current_run_id": current.run_id,
                    "previous_completed_at": previous.completed_at.isoformat(),
                    "current_completed_at": current.completed_at.isoformat(),
                    "previous_outcome": old_outcome,
                    "current_outcome": new_outcome,
                    "previous_value_json": old_value,
                    "current_value_json": new_value,
                    "changed": old_outcome != new_outcome or old_value != new_value,
                }
            )
    return rows


def _json_value(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), default=str)


def _write_csv(
    path: Path,
    rows: list[dict[str, object]],
    *,
    fieldnames: tuple[str, ...] | None = None,
) -> None:
    if fieldnames is None:
        if not rows:
            raise ValueError(f"cannot infer columns for empty export {path.name}")
        fieldnames = tuple(rows[0])
    descriptor, temporary_name = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    temporary = Path(temporary_name)
    try:
        with os.fdopen(descriptor, "w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=fieldnames)
            writer.writeheader()
            writer.writerows(rows)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    except BaseException:
        temporary.unlink(missing_ok=True)
        raise


def _write_text(path: Path, content: str) -> None:
    descriptor, temporary_name = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    temporary = Path(temporary_name)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    except BaseException:
        temporary.unlink(missing_ok=True)
        raise
