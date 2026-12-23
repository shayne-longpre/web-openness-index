"""Offline accounting for the original sample, including domains we never visited."""

import json
import re
from collections import Counter

if __package__:
    from .site_frame import breakdown, evidence, responded
    from .wave_report import write
else:
    from site_frame import breakdown, evidence, responded
    from wave_report import write


def _coverage(targets, observations):
    groups = breakdown(targets, observations)
    counts = {k: sum(g[k] for g in groups.values()) for k in ("responded", "rules", "html")}
    return {**counts, "by_kind": groups}


def _code(value):
    return value if re.fullmatch(r"[A-Za-z0-9_]{1,64}", value or "") else "unknown"


def _reason(last, end):
    if end in {"excluded", "landing_excluded", "opt_out", "interrupted", "replay_error", "error"}:
        return end
    if end.startswith("held_"):
        return "held"
    home = (last.get("home") or {}).get("result")
    result = home or last.get("rules")
    if last.get("redirect_stop") == "challenge_or_ambiguous":
        return "challenge_or_ambiguous"
    if result == "redirect" or (not home and last.get("redirect_stop")):
        return "redirect:" + _code(last.get("redirect_stop") or "reason_unrecorded")
    if result == "truncated":
        return "partial_page" if home else "partial_rules"
    if result == "other_http":
        status = (last.get("status") or [None])[-1]
        return f"http_{status}" if type(status) is int and 100 <= status < 600 else "unknown"
    if result in {"parsed", "missing"}:
        return "no_page_attempt"
    return _code(result)


def _dns_checks(path, observations):
    checks = {}
    if path.exists():
        for row in map(json.loads, path.read_text().splitlines()):
            host = row["host"]
            if host in checks or not any(
                r.get("rules") == "URLSafetyError" for r in observations.get(host, ())
            ):
                raise ValueError("duplicate or unexpected address check")
            checks[host] = _code(row["result"])
    return checks


def _markdown(data):
    before, after = data["before"], data["after"]
    lines = [
        "# What we could measure",
        "",
        f"Of **{data['planned']:,} sampled names**, **{after['responded']}** sent some response "
        "(including errors and redirects). Counts are unweighted.",
        "",
        "| What we received | Before this follow-up | Now | Gain |",
        "| --- | ---: | ---: | ---: |",
        *(
            f"| {title} | {before[k]} | {after[k]} | +{after[k] - before[k]} |"
            for k, title in (
                ("responded", "Any reply"),
                ("rules", "Readable crawler rules or confirmed missing file"),
                ("html", "Complete homepage or landing HTML"),
            )
        ),
        "",
        "The counts overlap. A page response does not establish free article access. "
        "Site types are estimates made before collection.",
        "",
        "| Likely use | Sampled | Any reply | Rules known | Complete page |",
        "| --- | ---: | ---: | ---: | ---: |",
    ]
    kinds = {"site": "Site or app", "infrastructure": "Infrastructure", "shared": "Shared service"}
    for key, group in sorted(after["by_kind"].items(), key=lambda item: -item[1]["total"]):
        name = kinds.get(key, "Unknown")
        lines.append(
            f"| {name} | {group['total']} | {group['responded']} | "
            f"{group['rules']} | {group['html']} |"
        )
    lines.append(
        f"| **All** | {data['planned']:,} | {after['responded']} | "
        f"{after['rules']} | {after['html']} |"
    )
    lines.extend(
        [
            "",
            f"## Why {data['planned'] - after['html']} pages are missing",
            "",
            "Each missing page appears once, by last outcome. A failed visit is not proof "
            "of a block.",
            "",
        ]
    )
    labels = {
        "held": "Intentionally held offline",
        "opt_out": "Opted out",
        "excluded": "Crawler rules excluded our visit",
        "landing_excluded": "Crawler rules excluded the landing page",
        "challenge_or_ambiguous": "Challenge or ambiguous response",
        "http_403": "Access refused (403), no distinct challenge signal",
        "http_429": "Rate limited (429)",
        "URLSafetyError": "Address lookup or safety check failed",
        "unrecognized": "Could not interpret crawler rules",
        "partial_page": "Page exceeded the capture limit",
        "DomainDeferred": "Deferred by our request limits",
        "other_body": "Not a usable HTML page",
        "DNSNoAddress": "No address found",
        "NonPublicAddress": "Non-public address; connection not attempted",
        "DNSTemporaryFailure": "Temporary address lookup failure",
        "DNSTimeout": "Address lookup timed out",
        "DNSResolutionError": "Other address lookup error",
        "public_address": "Public address found",
    }
    reasons = Counter()
    for key, n in data["outcomes"].items():
        if key == "html":
            continue
        if key.startswith("redirect:"):
            label = "Redirect not followed to a page"
        elif key.startswith("http_"):
            label = labels.get(key, "Other HTTP response")
        elif key.endswith(("Error", "Timeout", "Refused")) and key not in labels:
            label = "Connection, protocol or timeout error"
        else:
            label = labels.get(key, key.replace("_", " "))
        reasons[label] += n
    lines.extend(f"- {n} — {label}" for label, n in reasons.most_common())
    if panel := data.get("browser_panel"):
        lines.extend(
            [
                "",
                "## Cross-check against Chrome browsing data",
                "",
                f"**{panel['matched']}** names matched an HTTPS address (bare or www) "
                "in the November 2026 Chrome UX top million. "
                f"**{panel['single']}** matched exactly one address. At that specific address we "
                f"measured rules for **{panel['rules']}** and pages for **{panel['html']}**. "
                "These are not extra sites. Missing from this list does not mean offline.",
            ]
        )
    if data["dns"]:
        lines.extend(
            [
                "",
                "Separate address recheck (no page request; earlier outcomes unchanged):",
                "",
                *(f"- {n} — {labels.get(k, k)}" for k, n in data["dns"].items()),
            ]
        )
    lines.extend(
        ["", "[Detailed counts](outcomes.json) · [One row per domain](outcomes.jsonl)", ""]
    )
    return "\n".join(lines)


def publish(targets, observations, results, directory, *, origins=None, dns_path=None):
    """Keep successes from either pass; use the last attempted step to explain gaps."""
    before = _coverage(targets, observations)
    combined = dict(observations)
    for host, result in results.items():
        if host not in observations or result["host"] != host:
            raise ValueError("unexpected follow-up")
        combined[host] = [*observations[host], *result["observations"]]
    after = _coverage(targets, combined)
    checks = _dns_checks(dns_path or directory / "dns.jsonl", observations)
    panel = Counter(matched=len(origins or {}), single=0, html=0, rules=0)
    rows = []
    for target in targets:
        host = target["host"]
        history = combined.get(host, [])
        last = history[-1] if history else {}
        end = results.get(host, last).get("end", "")
        rules, html = evidence(history)
        addresses = (origins or {}).get(host, {})
        if len(addresses) == 1:
            panel["single"] += 1
            # An apex observation cannot substitute for a documented www origin.
            exact = [r for r in history if f"https://{r['host']}/" in addresses]
            known, complete = evidence(exact)
            panel["rules"] += known
            panel["html"] += complete
        step = "page" if last.get("home") else "rules" if last.get("rules") else None
        rows.append(
            {
                "host": host,
                "kind": target.get("review", {}).get("candidate_kind", "unknown"),
                "responded": responded(history),
                "rules": rules,
                "html": html,
                "last_step": step,
                "last_host": last.get("host") if step else None,
                "outcome": "html" if html else _reason(last, end),
                "dns_check": checks.get(host),
                "browser_origins": addresses,
            }
        )
    data = {
        "planned": len(targets),
        "before": before,
        "after": after,
        "added": {k: after[k] - before[k] for k in ("rules", "html")},
        "outcomes": Counter(r["outcome"] for r in rows),
        "dns": Counter(checks.values()),
    }
    if origins is not None:
        data["browser_panel"] = panel
    write(directory / "outcomes.jsonl", "".join(json.dumps(r) + "\n" for r in rows))
    write(directory / "outcomes.json", json.dumps(data, indent=2, sort_keys=True) + "\n")
    write(directory / "outcomes.md", _markdown(data))
    return data
