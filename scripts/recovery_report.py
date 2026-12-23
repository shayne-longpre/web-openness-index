"""Compare a redirect-only recovery with the frozen wave. Count domains, not requests."""

import json
from collections import Counter
from datetime import UTC, datetime
from itertools import pairwise

if __package__:
    from .wave_report import write
else:
    from wave_report import write


def _known(row):
    return row.get("rules") in {"parsed", "missing"}


def _html(row):
    return (row.get("home") or {}).get("result") == "html"


def _metric(baseline, results, predicate):
    before = sum(map(predicate, baseline.values()))
    split = Counter()
    for host, result in results.items():
        if predicate(baseline[host]):
            continue
        # Prefer the exact host and root if multiple observations resolved the same gap.
        matches = [obs for obs in result["observations"] if predicate(obs)]
        if matches:
            other, landing = min((obs["host"] != host, bool(obs.get("landing"))) for obs in matches)
            split[("changed" if other else "same") + ("_landing" if landing else "_root")] += 1
    added = split.total()
    return {
        "before": before,
        "added": added,
        "after": before + added,
        "gain_pp": round(100 * added / len(baseline), 3),
        "same_host": split["same_root"] + split["same_landing"],
        "changed_host": split["changed_root"] + split["changed_landing"],
        "root": split["same_root"] + split["changed_root"],
        "landing": split["same_landing"] + split["changed_landing"],
        "split": dict(split),
    }


def _gaps(times):
    return [(b - a).total_seconds() for a, b in pairwise(sorted(times))]


def _minimum(gaps):
    return round(min(gaps), 3) if gaps else None


def _progress(data):
    def line(title, metric):
        left, right = metric["before"], metric["after"]
        n = data["planned"]
        return (
            f"| {title} | {left} ({left / n:.1%}) | {right} ({right / n:.1%}) | "
            f"+{metric['added']} | +{metric['gain_pp']:g} pp | {metric['changed_host']} |"
        )

    home = data["home"]
    state = "Paused" if data["stop_file"] else "Targeted recovery"
    if not data["stop_file"] and data["recorded"] == data["eligible"]:
        state += " · complete"
    return f"""# {state}

**{data["recorded"]:,} of {data["eligible"]:,} eligible entries** · {data["updated_at"][:19]} UTC

Coverage across the original **{data["planned"]:,} domains**, including unvisited entries.
Each domain counts once per row. Changes are in percentage points (pp).

| Evidence | Before | Now | Added | Change | Added on alternate host |
| --- | ---: | ---: | ---: | ---: | ---: |
{line("Rules parsed or confirmed absent", data["rules"])}
{line("Complete homepage or landing HTML", home)}

New HTML: {home["root"]} at a root, {home["landing"]} on an approved landing path.
Alternate-host observations add domain coverage without replacing the original host's record.
An unresolved redirect or failed request does not establish a block.

**Recovery only:** {data["dispatches"]} requests. Sites returning 429: {data["rate_limited"]}.
Interrupted or analysis errors: {data["errors"]}. Sites with an attempt that returned no HTTP
status: {data["sites_without_status_on_attempt"]}. Shortest recorded intervals (seconds):
{data["min_global_gap_s"] if data["min_global_gap_s"] is not None else "—"} globally,
{data["min_site_gap_s"] if data["min_site_gap_s"] is not None else "—"} within a site.

[Counts and outcomes](coverage.json) · [Per-origin observations](recovered.jsonl)
"""


def publish(baseline, results, directory, eligible):
    if (
        not baseline
        or not len(results) <= eligible <= len(baseline)
        or results.keys() - baseline.keys()
    ):
        raise ValueError("unexpected recovery sample")
    starts, local, rows = [], [], []
    ends, labels = Counter(), Counter()
    limited = errors = no_status = 0
    for host, row in sorted(results.items()):
        if row["host"] != host or any(
            obs["host"].removeprefix("www.") != host.removeprefix("www.")
            for obs in row["observations"]
        ):
            raise ValueError("unexpected observation host")
        times = [datetime.fromisoformat(s) for s in row["dispatch"]]
        if any(t.tzinfo is None for t in times):
            raise ValueError("missing timezone")
        starts.extend(times)
        local.extend(_gaps(times))
        ends[row["end"]] += 1
        limited += 429 in row["status"]
        no_status += None in row["status"]
        errors += bool(
            row.get("error")
            or row["end"] in {"error", "interrupted", "replay_error"}
            or any(
                obs.get("error") or obs.get("end") == "replay_error" for obs in row["observations"]
            )
        )
        labels.update({obs["label_check"] for obs in row["observations"] if obs.get("label_check")})
        rows.append(json.dumps(row, sort_keys=True) + "\n")
    data = {
        "planned": len(baseline),
        "eligible": eligible,
        "recorded": len(results),
        "updated_at": datetime.now(UTC).isoformat(),
        "rules": _metric(baseline, results, _known),
        "home": _metric(baseline, results, _html),
        "dispatches": len(starts),
        "min_global_gap_s": _minimum(_gaps(starts)),
        "min_site_gap_s": _minimum(local),
        "rate_limited": limited,
        "errors": errors,
        "sites_without_status_on_attempt": no_status,
        "stop_file": (directory / "STOP").exists(),
        "end": dict(ends),
        "labels": dict(labels),
    }
    write(directory / "recovered.jsonl", "".join(rows))
    write(directory / "coverage.json", json.dumps(data, indent=2, sort_keys=True) + "\n")
    write(directory / "progress.md", _progress(data))
    return data
