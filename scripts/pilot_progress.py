"""Freeze comparable rounds of the same domain panel. Never substitute archive answers."""

import argparse
import hashlib
import json
import os
import re
from collections import Counter

if __package__:
    from . import pilot_quality as quality
    from .pilot_coverage import OUT, read
    from .pilot_indicators import GROUPS, KEYS, MEASURED
else:
    import pilot_quality as quality
    from pilot_coverage import OUT, read
    from pilot_indicators import GROUPS, KEYS, MEASURED

# A landing-page screen, not a substitute for the four browser questions.
CORE = {
    "human.http_access_disposition",
    "infrastructure.challenge_response",
    "human.paywall_detected",
    "human.login_required",
    "crawler.purpose_policies",
    "crawler.page_directives",
    "crawler.content_signals",
    "agent.access_declarations",
    "agent.webmcp_forms",
    "agent.tollbit_gateway",
}
# Bump for incompatible answer rules even when the wording stays the same.
METHOD = 1


def _signature(rows):
    # Row positions in the private baseline define the fixed usable-page cohort.
    roster = [(r["sample"], r["domain"]) for r in rows]
    if (
        not roster
        or len({h for h, _ in roster}) != len(roster)
        or len({d for _, d in roster}) != len(roster)
    ):
        raise ValueError("empty or duplicate panel")
    identity = [METHOD, GROUPS, sorted(CORE), roster]
    return hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()


def usable(row):
    return quality.result(row.get("followup", {}).get("measurement", row["project"])) == "html"


def _tally(rows, selected):
    answers = Counter()
    core = 0
    for i in selected:
        cells = quality.resolved_cells(rows[i])
        found = {k for k, c in cells.items() if c["status"] in MEASURED}
        answers.update(found)
        core += found >= CORE
    return {"sites": len(selected), "core": core, "answered": {k: answers[k] for k in KEYS}}


def compare(rows, data, history):
    """Compute the same two denominators even if sites become unavailable later."""
    signature = _signature(rows)
    if any(record["signature"] != signature for record in history):
        raise ValueError("panel or indicator definition changed; start a separate series")
    fixed = history[0]["fixed"] if history else [i for i, r in enumerate(rows) if usable(r)]
    if any(type(i) is not int or not 0 <= i < len(rows) for i in fixed) or fixed != sorted(
        set(fixed)
    ):
        raise ValueError("invalid fixed cohort")
    current = {
        "signature": signature,
        "fixed": fixed,
        "as_of": data["as_of"],
        "panel": whole_panel(rows),
        "pages": _tally(rows, fixed),
        "counts": data["quality"]["counts"],
        "outcomes": data["quality"]["outcomes"],
    }
    # A validation-only round may add confidence without adding a single answer.
    # Keep it distinct from the previous frozen result in the timeline.
    if stats := data.get("browser_evidence"):
        current["browser_grades"] = stats["by_check"]
    for record in [*history, current]:
        if record["fixed"] != fixed:
            raise ValueError("changed fixed cohort")
        for scope, size in (("panel", len(rows)), ("pages", len(fixed))):
            group = record[scope]
            answers = group["answered"]
            if (
                group["sites"] != size
                or set(answers) != set(KEYS)
                or type(group["core"]) is not int
                or any(type(n) is not int or not 0 <= n <= size for n in answers.values())
                or not 0 <= group["core"] <= min(answers[k] for k in CORE)
            ):
                raise ValueError("invalid indicator checkpoint")
        if sum(record["panel"]["answered"].values()) != record["counts"]["measured"]:
            raise ValueError("indicator and panel totals disagree")
        pages, panel = record["pages"], record["panel"]
        outside = panel["sites"] - pages["sites"]
        differences = [panel["answered"][k] - pages["answered"][k] for k in KEYS]
        if not all(0 <= n <= outside for n in [*differences, panel["core"] - pages["core"]]):
            raise ValueError("fixed-cohort counts cannot fit the panel")
        outcomes = record["outcomes"]
        if any(type(n) is not int or n < 0 for n in outcomes.values()) or sum(
            outcomes.values()
        ) != len(rows):
            raise ValueError("outcomes do not partition the panel")
    return current


def series(rows, data, saved):
    """Keep the prior comparison visible when refreshing a just-frozen report."""
    current = compare(rows, data, saved)
    if len(saved) > 1 and saved[-1] == dict(current, label=saved[-1]["label"]):
        saved = saved[:-1]
    return [*saved, dict(current, label="Now")]


def history(directory):
    return [json.loads(p.read_text()) for p in sorted(directory.glob("*.json"))]


def freeze(directory, label, rows, data):
    """Only an explicit checkpoint advances the comparison."""
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9 _-]{0,47}", label):
        raise ValueError("invalid round label")
    directory.mkdir(mode=0o700, exist_ok=True)
    prior = history(directory)
    if label in {"Now", "Before expansion"} or any(item["label"] == label for item in prior):
        raise ValueError("round already saved")
    if data["quality"] != quality.totals(rows):
        raise ValueError("scorecard does not match panel; regenerate it before freezing")
    record = compare(rows, data, prior)
    if data.get("rounds") and data["rounds"][-1] != dict(record, label="Now"):
        raise ValueError("scorecard does not match panel; rebuild the round before freezing")
    path = directory / f"{len(prior) + 1:04}.json"
    with path.open("x", encoding="utf8") as f:
        json.dump(dict(label=label, **record), f, sort_keys=True)
    return path


def whole_panel(rows):
    return _tally(rows, range(len(rows)))


def at_least(group, percent):
    """Use integer thresholds: 999/1,000 never rounds to all sites."""
    n = group["sites"]
    return sum(n > 0 and 100 * count >= percent * n for count in group["answered"].values())


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--save", required=True, metavar="ROUND")
    os.umask(0o077)
    rows = list(read(OUT / "panel-v2.jsonl"))
    data = json.loads((OUT / "update.json").read_text())
    print(freeze(OUT / "checkpoints", cli.parse_args().save, rows, data))
