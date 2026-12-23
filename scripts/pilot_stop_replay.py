"""Re-read unclear HTML stops on their exact original visits. Never grant permission."""

from collections import Counter
from datetime import datetime

if __package__:
    from . import pilot_link_replay
    from . import pilot_sources as sources
    from .pilot_notices import notice
else:
    import pilot_link_replay
    import pilot_sources as sources
    from pilot_notices import notice


async def rescore(rows, targets):
    """Replace the summary only, keeping all 37 cells and original status codes intact."""
    counts = Counter()
    prior = None
    for i, row in enumerate(rows):
        v = row["project"]
        if "followup" in row or v.get("source") not in ("crux-wave-1", *sources.PRIOR):
            continue
        if v["rules_outcome"] == "html_instead" and v["page_outcome"] == "not_attempted":
            stage = "rules"
        elif v["page_outcome"] in {"possible_interstitial", "html"} and v["rules_known"]:
            stage = "page"
        else:
            continue
        host = row["sample"]
        target = targets[host]
        visit = sources.primary(target)
        if not visit and target["review_status"] == "prior_sample":
            if prior is None:
                prior = sources.prior_visits(targets.values())
            visit = prior.get(host)
        if not visit:
            continue
        rules = stage == "rules"
        req = visit["requests"][-1]
        landing = v["page_outcome"] == "html"
        if landing:
            # Share the exact landing, redirect chain and time checks used for link replay.
            pilot_link_replay._check_visit(target, v, visit)
        expected = req["url"] if landing else target["url"] + ("robots.txt" if rules else "")
        if not (
            host == target["host"] == v["sample"] == v["host"] == visit["host"]
            and target["domain"] == row["domain"] == v["domain"]
            and target["url"] == f"https://{host}/"
            and visit["source"] == v["source"]
            and (landing or not visit.get("redirects"))
            and not visit.get("rules_redirects")
            and len(visit["requests"]) == (1 if rules else 2)
            and req["url"] == req.get("final_url", req["url"]) == expected
            and req["at"] == v["at"]
            and datetime.fromisoformat(req["at"]).tzinfo
            and req["status"] == v[stage + "_status"] == 200
            and req["sha256"]
            and not req["error"]
            and not req["truncated"]
        ):
            raise ValueError("stop receipt differs from the measured visit")
        response = await sources.SavedVisit([req]).get(expected)
        if code := notice(response, rules=rules):
            key = stage + "_outcome"
            evidence = dict(
                stage=stage, previous=v[key], sha256=req["sha256"], at=v["at"], host=host
            )
            rows[i] = dict(row, project={**v, key: code, "stop_evidence": evidence})
            counts[code] += 1
    return counts
