"""One row per sampled Chrome domain. Never export request URLs or page content."""

import json
from collections import Counter, defaultdict
from datetime import UTC, datetime

from web_openness.domains import registrable_domain
from web_openness.probes.access_rules import PANEL

if __package__:
    from .recovery_report import _gaps
    from .site_frame import evidence
    from .wave_outcomes import _reason
    from .wave_report import write
else:
    from recovery_report import _gaps
    from site_frame import evidence
    from wave_outcomes import _reason
    from wave_report import write


def _root_policy(host, observations):
    """Never borrow a www rule for the bare address or infer permission from failure."""
    for obs in observations:
        if obs["host"] == host and obs.get("rules") == "parsed" and "root_excludes" in obs:
            excluded = set(obs["root_excludes"])
            return {purpose: len(excluded.intersection(names)) for purpose, names in PANEL.items()}
    return None


def _row(target, result):
    host, domain = target["host"], target["domain"]
    review = target.get("review_status", "needs_review")
    if review not in {
        "needs_review",
        "eligible",
        "archive_only",
        "opt_out",
        "prior_sample",
        "screened_out",
    }:
        raise ValueError("unexpected review status")
    allowed = {domain, "www." + domain}
    if host not in allowed or registrable_domain(host) != domain:
        raise ValueError("unexpected sample host")
    if result is not None and (review != "eligible" or result["host"] != host):
        raise ValueError("unexpected visit")
    result = result or {}
    observations = result.get("observations", [])
    if any(o["host"] not in allowed for o in observations):
        raise ValueError("unexpected observation host")
    last = observations[-1] if observations else {}
    rules, html = evidence(observations)
    exact_rules, exact_html = evidence([o for o in observations if o["host"] == host])
    home = last.get("home") or {}
    if html != (home.get("result") == "html"):
        raise ValueError("visit continued after a complete page")
    outcome = "pending" if review == "eligible" else review
    if result:
        outcome = _reason(last, result["end"])
    statuses = result.get("status", [])
    return dict(
        host=host,
        domain=domain,
        stratum_upper=target["stratum_upper"],
        review_status=review,
        attempted=bool(statuses or result.get("dispatch")),
        responded=any(statuses),
        rules=rules,
        html=html,
        exact_rules=exact_rules,
        exact_html=exact_html,
        root_exclusions=_root_policy(host, observations),
        quality=home.get("quality", "unknown") if html else None,
        outcome=outcome,
        last_host=last.get("host"),
        last_step="page" if home else "rules" if last.get("rules") else None,
        rate_limited=429 in statuses,
    )


def _counts(rows):
    totals = {
        k: sum(r[k] for r in rows)
        for k in (
            "attempted",
            "responded",
            "rules",
            "exact_rules",
            "html",
            "exact_html",
            "rate_limited",
        )
    }
    eligible = sum(r["review_status"] == "eligible" for r in rows)
    pending = sum(r["outcome"] == "pending" for r in rows)
    return dict(
        planned=len(rows),
        eligible=eligible,
        recorded=eligible - pending,
        pending=pending,
        static_text=sum(r["quality"] == "static_text" for r in rows),
        **totals,
    )


def _gap(row):
    reason = row["outcome"]
    if reason in {"excluded", "landing_excluded"}:
        return "Crawler rules excluded the requested path"
    if reason in {
        "challenge_or_ambiguous",
        "http_401",
        "http_402",
        "http_403",
        "http_407",
        "http_451",
    }:
        step = "Page" if row["last_step"] == "page" else "Rules file"
        if reason == "challenge_or_ambiguous":
            return step + ": challenge or ambiguous marker"
        return step + ": restricted response (" + reason.removeprefix("http_") + ")"
    if reason == "http_429":
        return "Rate limited"
    if reason.startswith("redirect:"):
        return "Redirect not followed to a page"
    if reason.startswith("DNS") or reason in {"URLSafetyError", "NonPublicAddress"}:
        return "Address lookup or safety check"
    if reason.endswith(("Error", "Timeout", "Refused")):
        return "Connection or transport error"
    if reason in {"error", "interrupted", "replay_error"}:
        return "Interrupted visit or processing error"
    if reason in {"partial_page", "partial_rules"}:
        return "Incomplete response"
    if reason == "unrecognized":
        return "Unrecognized rules"
    return "Other response or local stop"


def _markdown(data):
    n = data["attempted"]
    screen = data["screening"]
    state = "Paused" if data["stop_file"] else "In progress" if data["pending"] else "Recorded"

    def rate(key):
        return f"{data[key]} ({data[key] / n:.1%})" if n else "—"

    lines = [
        f"# Chrome sample · {state}",
        "",
        f"**{data['recorded']:,} of {data['eligible']:,} eligible sites recorded** · "
        f"{data['pending']:,} pending · {data['updated_at'][:19]} UTC",
        "",
        f"Of {data['planned']:,} sampled names, {screen['archive_only']} were archive-only, "
        f"{screen['prior_sample']} set aside from prior rounds, {screen['opt_out']} opted out "
        f"and {screen['screened_out'] + screen['needs_review']} not cleared. "
        "Chrome supplied the address list, not these responses.",
        "",
        f"## Evidence from {n:,} attempted sites",
        "",
        "| What we received | At either address | On the chosen host |",
        "| --- | ---: | ---: |",
        f"| Any HTTP reply, including errors | {rate('responded')} | — |",
        f"| Crawler rules read or confirmed missing | {rate('rules')} | {rate('exact_rules')} |",
        f"| Complete HTML page | {rate('html')} | {rate('exact_html')} |",
        f"| At least 50 letters or digits in the page source | {rate('static_text')} | — |",
        "",
        "Unweighted coverage, not openness. Each row counts a site once. A redirect may lead "
        "between the bare name and www. Menus and errors can contain text; scripts do not count.",
        "",
        "| Chrome rank band | Sample | Eligible | Attempted | Replies | Rules | HTML | Text |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    lower = 1
    for band, group in data["by_stratum"].items():
        lines.append(
            f"| {lower:,}-{int(band):,} | {group['planned']} | {group['eligible']} | "
            f"{group['attempted']} | {group['responded']} | {group['rules']} | "
            f"{group['html']} | {group['static_text']} |"
        )
        lower = int(band) + 1
    if data["policies"]:
        lines += [
            "",
            "## Which crawlers do the rules exclude from the homepage?",
            "",
            "Only parsed files on the chosen host count. Each row groups sites by how many "
            "of the listed bots their rules exclude, including wildcard defaults. "
            "We did not send requests as those bots.",
            "",
            "| Purpose | Bots compared | None | Some | All |",
            "| --- | ---: | ---: | ---: | ---: |",
        ]
        labels = {
            "search": "Web search",
            "ai_training": "AI training",
            "ai_search": "AI search",
            "user_requested": "User-requested fetches",
        }
        for key, group in data["policies"].items():
            lines.append(
                f"| {labels[key]} | {len(PANEL[key])} | {group['none']} | "
                f"{group['some']} | {group['all']} |"
            )
    lines += [
        "",
        f"## Why {n - data['html']:,} attempts lacked a complete page",
        "",
        *(f"- {count} — {label}" for label, count in data["gaps"].most_common()),
        "",
        "A refusal at the rules file does not establish a page refusal.",
        "",
        f"**{data['dispatches']:,} logged requests** · {data['rate_limited']} sites returned 429 · "
        f"{data['errors']} interrupted visits or processing errors. Shortest gaps in seconds: "
        f"{data['min_global_gap_s'] if data['min_global_gap_s'] is not None else '—'} overall; "
        f"{data['min_site_gap_s'] if data['min_site_gap_s'] is not None else '—'} within a site.",
        "",
        "[Counts](coverage.json) · [One row per sampled name](outcomes.jsonl)",
        "",
    ]
    return "\n".join(lines)


def publish(targets, results, directory):
    """Recompute a snapshot from the frozen roster and completed claims, without network I/O."""
    if len({t["domain"] for t in targets}) != len(targets) or results.keys() - {
        t["host"] for t in targets
    }:
        raise ValueError("unexpected or duplicate sample")
    rows = [_row(t, results.get(t["host"])) for t in targets]
    strata = defaultdict(list)
    policies = defaultdict(Counter)
    for row in rows:
        strata[row["stratum_upper"]].append(row)
        for purpose, n in (row["root_exclusions"] or {}).items():
            policies[purpose][
                "none" if n == 0 else "all" if n == len(PANEL[purpose]) else "some"
            ] += 1
    starts, gaps = [], []
    for result in results.values():
        times = [datetime.fromisoformat(s) for s in result["dispatch"]]
        if any(t.tzinfo is None for t in times):
            raise ValueError("missing dispatch timezone")
        starts.extend(times)
        gaps.extend(_gaps(times))
    data = dict(
        **_counts(rows),
        policies=policies,
        by_stratum={str(k): _counts(v) for k, v in sorted(strata.items())},
        screening=Counter(r["review_status"] for r in rows),
        outcomes=Counter(r["outcome"] for r in rows),
        quality=Counter(r["quality"] for r in rows if r["html"]),
        gaps=Counter(_gap(r) for r in rows if r["attempted"] and not r["html"]),
        errors=sum(r["outcome"] in {"interrupted", "error", "replay_error"} for r in rows),
        dispatches=len(starts),
        min_global_gap_s=min(_gaps(starts), default=None),
        min_site_gap_s=min(gaps, default=None),
        first_dispatch_at=min(starts).isoformat() if starts else None,
        last_dispatch_at=max(starts).isoformat() if starts else None,
        updated_at=datetime.now(UTC).isoformat(),
        stop_file=(directory / "STOP").exists(),
    )
    write(directory / "outcomes.jsonl", "".join(json.dumps(r) + "\n" for r in rows))
    write(directory / "coverage.json", json.dumps(data, indent=2, sort_keys=True) + "\n")
    write(directory / "progress.md", _markdown(data))
    return data
