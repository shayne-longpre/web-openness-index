"""Compare rules for a newly selectable link, never fetch or relabel the work."""

import hashlib
from collections import Counter
from datetime import datetime

from web_openness.probes import RobotsProbe
from web_openness.probes.base import ProbeContext
from web_openness.redirects import recovery_url

if __package__:
    from . import pilot_matrix as matrix
    from . import pilot_sources as sources
else:
    import pilot_matrix as matrix
    import pilot_sources as sources

KEY = "crawler.work_policy_delta"
_GAPS = {
    ("not_applicable", "no_eligible_static_link"),
    ("unknown", "insufficient_static_content"),
    ("unknown", "selection_unavailable"),
}
_IDENTITY = ("sample", "host", "source", "at", "html_sha256")


def _eligible(row):
    m = row["project"]
    cell = m["cells"][KEY]
    return (
        not row.get("followup")
        and not m.get("work")
        and not m.get("selection")
        and m["page_outcome"] == "html"
        and m["rules_known"]
        and (cell["status"], cell.get("reason")) in _GAPS
    )


def verified_cell(row):
    """Reject accidental reuse of a replay on a different visit or sampled page."""
    record, m = row["link_replay"], row["project"]
    cell = record["cell"]
    if not (
        _eligible(row)
        and row["sample"] == m["sample"]
        and m["html_sha256"]
        and all(record[k] == m[k] for k in _IDENTITY)
        and record["version"] == 3
        and cell["status"] == "observed"
        and cell["value"].get("comparison_only") is True
    ):
        raise ValueError("mismatched link-policy replay")
    return cell


def _check_visit(target, m, visit):
    rules, page = visit["requests"]
    hops = visit.get("redirects", [])
    times = [datetime.fromisoformat(r["at"]) for r in (rules, *hops, page)]
    if not (
        target["host"] == m["sample"] == m["host"] == visit["host"]
        and visit["source"] == m["source"]
        and target["url"] == f"https://{m['host']}/"
        and rules["url"] == target["url"] + "robots.txt"
        and rules["status"] == m["rules_status"]
        and page["status"] == m["page_status"] == 200
        and page["at"] == m["at"]
        and page["sha256"] == m["html_sha256"]
        and m["html_sha256"]
        and all(t.tzinfo for t in times)
        and times == sorted(times)
        and (times[-1] - times[0]).total_seconds()
        <= matrix.crux_pilot.CONFIG.domain_timeout_seconds
        and [r["status"] for r in hops] == m.get("redirect_statuses", [])
    ):
        raise ValueError("link replay does not match the original visit")
    url = target["url"]
    for hop in hops:
        dest = hop.get("safe_redirect")
        if not (
            hop["status"] in {301, 302, 303, 307, 308}
            and hop["url"] == url
            and dest
            and recovery_url(url, dest, expanded=True) == dest
        ):
            raise ValueError("unverified link replay redirect")
        url = dest
    if page["url"] != url:
        raise ValueError("unexpected link replay landing")


async def _replay(target, m, visit):
    _check_visit(target, m, visit)
    rules, page = visit["requests"]
    ctx = ProbeContext(
        m["host"],
        "https://" + m["host"],
        matrix.crux_pilot.CONFIG,
        sources.SavedVisit([rules]),
        target_url=page["url"],
    )
    policy_cells = {}
    matrix.record(policy_cells, await RobotsProbe().collect(ctx))
    if (
        "robots_policy" not in ctx.shared
        or matrix.rules_outcome(ctx.shared["robots_response"], True) != m["rules_outcome"]
        or any(k in m["cells"] and m["cells"][k] != v for k, v in policy_cells.items())
    ):
        raise ValueError("unverified link replay policy")
    ctx.shared["homepage_response"] = await sources.saved_page(page)
    job = matrix.pilot_followup.candidates(ctx, version=3)
    if not job["work"]:
        return None
    quality = m["cells"]["human.source_text"].get("value")
    old = matrix.pilot_followup.candidates(ctx)
    if matrix._path_difference(ctx, old, quality) != m["cells"][KEY]:
        raise ValueError("original work choice changed")
    cell = matrix._path_difference(ctx, job, quality)
    cell["value"]["comparison_only"] = True
    return dict(
        **{k: m[k] for k in _IDENTITY},
        landing_sha256=hashlib.sha256(page["url"].encode()).hexdigest(),
        rules_at=rules["at"],
        rules_sha256=rules["sha256"],
        candidate_sha256=hashlib.sha256(job["work"].encode()).hexdigest(),
        version=3,
        tier=job["tier"],
        kind=job["kind"],
        cell=cell,
    )


async def rescore(rows, targets):
    """Only original visits retain the exact policy and HTML. Keep their cells intact."""
    prior = None
    counts = Counter()
    for row in rows:
        if not _eligible(row):
            continue
        host = row["sample"]
        target = targets[host]
        if host != target["host"]:
            raise ValueError("link replay target mismatch")
        visit = sources.primary(target)
        if not visit and target["review_status"] == "prior_sample":
            if prior is None:
                prior = sources.prior_visits(targets.values())
            visit = prior.get(host)
        if visit and (record := await _replay(target, row["project"], visit)):
            row["link_replay"] = record
            row["ever_measured"] = sorted(set(row["ever_measured"]) | {KEY})
            counts[row["project"]["cells"][KEY]["status"]] += 1
    return counts
