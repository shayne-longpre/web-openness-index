"""Offline replay: report homepage evidence separately from the frozen classifications."""

import asyncio
import fcntl
import gzip
import json
import os
from collections import Counter
from datetime import UTC, datetime
from tempfile import NamedTemporaryFile

from web_openness.domain_labels import load_labels

if __package__:
    from . import first_wave, replay_static_pilot, wave_audit
else:
    import first_wave
    import replay_static_pilot
    import wave_audit


def compare(evidence, prior):
    """Count new pairs only when a specific role and subject have supporting evidence."""
    if not evidence:
        return "no_signal"
    if evidence["status"] == "conflict":
        return "conflict"
    pair = (evidence["function"], evidence["topic"])
    if prior:
        expected = (prior.function, prior.topic)
        if prior.hold or prior.evidence == "legacy" or prior.kind != "site":
            return "review_required"
        if any(value and value != old for value, old in zip(pair, expected, strict=True)):
            return "conflict"
        if "reviewed_topic" in prior.facets():
            return "consistent" if all(pair) else "partial_match"
        if all(pair) and evidence["status"] in {"declared", "corroborated"}:
            return "candidate_supported"
    if all(pair) and evidence["status"] in {"declared", "corroborated"}:
        return "homepage_pair"
    return "hint"


async def reduce_visit(host, path, prior):
    try:
        with gzip.open(path) as stream:
            visit = json.load(stream)
        if visit["host"] != host or len(visit["requests"]) > 2:
            raise ValueError("unplanned receipt")
        result = await replay_static_pilot.analyze(visit, classify=True)
        home = result.get("home", {})
        if home.get("result") == "html":
            result["label_check"] = compare(home.get("classification"), prior)
        return result
    except Exception as exc:
        # A broken capture or parser must leave a visible gap, not trigger another visit.
        return {"host": host, "end": "replay_error", "error": type(exc).__name__}


def write(path, content):
    with NamedTemporaryFile("w", dir=path.parent, delete=False) as tmp:
        tmp.write(content)
    os.replace(tmp.name, path)


def progress(data, original):
    n, rules = data["total"], data["rules"]
    known = n["rules_known"]
    issues = sum(data["replay_errors"].values()) + n["invalid"] + n["partial"]
    state = (
        "Paused"
        if data["stop_file"]
        else ("All entries recorded" if n["recorded"] == n["planned"] else "Partial results")
    )
    return f"""# First wave · {state}

**{n["recorded"]:,} of {n["planned"]:,} entries recorded** · {data["updated_at"][:19]} UTC

| What happened | Count |
| --- | ---: |
| HTTP requests sent | {data["dispatches_logged"]} |
| Held offline or opted out | {n["held"]} |
| Interpretable rules or confirmed missing file | {known} |
| Explicit exclusions of our scanner | {data["end"]["excluded"]} |
| Complete HTML homepages | {n["home_html"]} |
| Complete homepages without prior labels | {n["html_without_prior_labels"]} |
| Prior supported function/topic pairs in the full sample | {original} |
| Additional provisional pairs from homepages | {data["new_provisional_pairs"]} |
| Conflicting homepage evidence | {data["label_checks"]["conflict"]} |

**Missing evidence is not a block.** Rules redirects: {rules["redirect"]}. DNS or address
safety failures: {rules["URLSafetyError"]}. Homepage redirects: {n["home_redirect"]}.
Truncated pages: {data["home"]["truncated"]}. Challenges or ambiguous homepage
headers: {data["home"]["challenge_or_ambiguous"]}.

**Checks:** {n["rate_limited"]} sites returned 429; {issues} read or replay errors.
Short request gaps: {data["short_global_gaps"]} across sites, {n["short_host_gaps"]} within a site.
The first 95 entries included one 2.429-second global gap. Subsequent dispatches use a
2.75-second minimum, plus the per-site floor of 10 seconds or a longer published delay.

This is a checkpoint, not a process monitor. [Full counts](coverage.json) · [Results](results.jsonl)
"""


class Results:
    def __init__(self, plan, labels, directory):
        self.plan = plan
        self.labels = labels
        self.directory = directory
        self.rows = {}

    async def add(self, host):
        path = self.directory / (host + ".json.gz")
        if path.exists() and path.stat().st_size:
            self.rows[host] = await reduce_visit(host, path, self.labels.get(host))

    async def load(self):
        for target in self.plan["targets"]:
            await self.add(target["host"])

    def publish(self):
        data = wave_audit.audit(self.plan, self.directory)
        changes = Counter()
        errors = Counter()
        rows = []
        enriched = []
        for target in self.plan["targets"]:
            host = target["host"]
            row = self.rows.get(host)
            if row:
                rows.append(json.dumps(row, sort_keys=True))
                if row["end"] == "replay_error":
                    errors[row["error"]] += 1
                if status := row.get("label_check"):
                    changes[status] += 1
                    if status in {"homepage_pair", "candidate_supported"}:
                        evidence = row["home"]["classification"]
                        review = {
                            **target.get("review", {}),
                            "label_status": status,
                            "reviewed_topic": evidence["topic"],
                            "reviewed_function": evidence["function"],
                        }
                        target = {**target, "review": review}
            enriched.append(target)
        data.update(
            label_checks=changes, replay_errors=errors, updated_at=datetime.now(UTC).isoformat()
        )
        write(self.directory / "results.jsonl", "".join(line + "\n" for line in rows))
        statuses = Counter(t.get("review", {}).get("label_status", "unknown") for t in enriched)
        added = changes["candidate_supported"] + changes["homepage_pair"]
        data["new_provisional_pairs"] = added
        data["label_status"] = statuses
        write(self.directory / "coverage.json", json.dumps(data, indent=2, sort_keys=True) + "\n")
        derived = {
            **self.plan,
            "targets": enriched,
            "label_status": statuses,
            "homepage_evidence_as_of": data["updated_at"],
        }
        write(self.directory / "augmented-plan.json", json.dumps(derived, sort_keys=True) + "\n")
        original = sum("reviewed_function" in t.get("review", {}) for t in self.plan["targets"])
        write(self.directory / "progress.md", progress(data, original))


async def current():
    results = Results(
        json.loads(first_wave.PLAN.read_bytes()), load_labels(first_wave.LABELS), first_wave.OUT
    )
    await results.load()
    results.publish()
    return results


if __name__ == "__main__":
    first_wave.frame()  # validate the frozen sample and evidence files
    with (first_wave.OUT / ".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        asyncio.run(current())
