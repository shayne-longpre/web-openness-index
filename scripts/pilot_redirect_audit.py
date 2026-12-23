"""Explain final redirect stops from the same visits as the scorecard, offline."""

from collections import Counter, defaultdict
from datetime import datetime

from web_openness.domains import registrable_domain
from web_openness.site_identity import relationship

if __package__:
    from . import pilot_archive, pilot_quality, pilot_recovery, pilot_sources, profile_wikidata
else:
    import pilot_archive
    import pilot_quality
    import pilot_recovery
    import pilot_sources
    import profile_wikidata


_LABELS = {
    "different_site": "Another site",
    "other_subdomain": "Another subdomain",
    "query_or_fragment": "Query string or fragment",
    "alternate_rules_path": "Unrecognized policy location",
    "rules_to_page": "Policy redirected to a webpage",
    "unapproved_path_or_form": "Path outside the approved set",
    "non_https": "Not HTTPS",
    "account_path": "Account or sign-in path",
    "verification_path": "Verification path",
    "self_redirect": "Redirect to itself",
    "loop": "Redirect loop",
    "budget": "Request limit",
    "hop_limit": "Redirect limit",
    "landing_policy_redirect": "Policy moved to another host",
    "challenge_or_ambiguous": "Challenge or ambiguous response",
    "truncated_redirect": "Truncated redirect response",
    "noncanonical_authority": "Unsupported address or port",
    "multiple_locations": "Multiple destinations",
    "missing_location": "Missing destination",
    "invalid_location": "Invalid destination",
    "unknown": "No verified reason",
}


def _stops(rows, targets):
    prior = aliases = None
    seen = set()
    for row in rows:
        host = row["sample"]
        follow = row.get("followup", {})
        m = follow.get("measurement", row["project"])
        if host not in targets or host in seen or m["sample"] != host:
            raise ValueError("unexpected redirect audit sample")
        seen.add(host)
        if pilot_quality.result(m) != "redirect":
            continue
        stage = "rules" if m["rules_outcome"] == "redirect" else "page"
        status = m[stage + "_status"]
        if status not in {301, 302, 303, 307, 308}:
            raise ValueError("missing redirect status")
        if m["source"] in {
            "paired",
            "redirect_recheck",
            "interruption_recovery",
            "delay_recovery",
            "size_recheck",
        }:
            stops = follow.get("stops", [])
            reason = stops[-1] if stops else None
        else:
            if m["source"] == "recovery":
                data = pilot_sources._read(pilot_recovery.OUT / (host + ".json.gz"))
                if data["result"]["host"] != host:
                    raise ValueError("wrong recovery visit")
                visit = data["visits"][-1]
            elif follow.get("group") == "saved_redirect":
                if aliases is None:
                    aliases = pilot_sources.verified_aliases(list(targets.values()))
                visit = aliases[host]
            elif m["source"] == "crux-wave-1":
                visit = pilot_sources.primary(targets[host])
            else:
                if prior is None:
                    prior = pilot_sources.prior_visits(targets.values())
                visit = prior.get(host)
            if not visit or visit["host"] != m["host"]:
                raise ValueError("missing redirect visit")
            hop = visit["requests"][-1]
            if (
                hop["at"] != m["at"]
                or hop["status"] != status
                or hop.get("redirect_host") != m.get("redirect_host")
            ):
                raise ValueError("changed redirect receipt")
            reason = hop.get("redirect_stop")
        yield row, m, stage, status, reason if reason in _LABELS else "unknown"


def audit(rows, targets):
    """One reason per unresolved site; never attribute an earlier stop to a later visit."""
    return _tally(_stops(rows, targets))


def _tally(stops):
    results = {"rules": Counter(), "page": Counter()}
    for _, _, stage, _, reason in stops:
        results[stage][reason] += 1
    return results


def _archives():
    for release in pilot_archive.RELEASES.values():
        if (release.cache / "index").is_dir():
            yield release.crawl, pilot_archive.index_outcomes(release, include_redirect_sites=True)


def review(rows, targets, *, archives=None, listings=None):
    """Annotate private rows only. Public summaries contain counts, never hostnames."""
    rows = list(rows)
    stops = list(_stops(rows, targets))
    archives = dict(_archives()) if archives is None else archives
    if listings is None:
        # The destination need not be in the sample. Read only cached facts for
        # the exact hosts seen here; never add a destination to the crawl roster.
        hosts = {
            h
            for row, m, stage, _, reason in stops
            if stage == "page"
            and reason == "different_site"
            and targets[row["sample"]].get("review_status") != "opt_out"
            for h in (m["host"], m.get("redirect_host"))
            if h
        }
        listings = profile_wikidata.evidence_for(
            profile_wikidata.DATA / "catalogs", (dict(host=h, domain=h) for h in hosts)
        )
    items = defaultdict(list)
    for fact in listings:
        items[fact["host"]].append((datetime.fromisoformat(fact["version"]), fact["category"]))
    counts = Counter()
    for row in rows:
        row.pop("site_identity", None)
        m = row.get("followup", {}).get("measurement", row["project"])
        sampled, actual = row["sample"], m["host"]
        if actual != sampled:
            domain = registrable_domain(sampled)
            if {sampled, actual} != {domain, "www." + domain}:
                raise ValueError("visit outside the sampled site")
            row["site_identity"] = {"kind": "www_alias"}
            counts["www_alias"] += 1
    for row, m, stage, status, reason in stops:
        if reason != "different_site":
            continue
        source, target = m["host"], m.get("redirect_host")
        at = datetime.fromisoformat(m["at"])
        history = {
            release: {k: past[k] for k in ("redirect_host", "status", "at")}
            for release, index in archives.items()
            if (past := index.get(source, {}).get(stage))
            and past["status"] in {301, 302, 303, 307, 308}
            and past.get("redirect_host")
            and datetime.fromisoformat(past["at"]) < at
        }
        previous = {past["redirect_host"] for past in history.values()}
        official = {host: {q for date, q in items[host] if date <= at} for host in (source, target)}
        kind = relationship(
            source, target, stage=stage, status=status, previous=previous, official=official
        )
        duration = "permanent" if status in {301, 308} else "temporary"
        evidence = dict(kind=kind, stage=stage, duration=duration, history=history)
        if source != row["sample"]:
            evidence["via_www_alias"] = True
        if kind == "migration_candidate":
            evidence["wikidata_item"] = next(iter(official[source]))
        row["site_identity"] = evidence
        counts[kind] += 1
        counts[stage + "_" + duration] += 1
        counts["known_destination"] += bool(target)
        counts["archived_" + stage] += bool(history)
        counts["varying_destinations"] += len(previous | ({target} if target else set())) > 1
    return _tally(stops), counts


def identity_markdown(stats):
    if not stats:
        return ""
    counts = Counter(stats)
    page = counts["page_permanent"] + counts["page_temporary"]
    total = page + counts["policy_route"]
    if not total:
        return ""
    known = counts["known_destination"]
    observation = (
        f"We kept the destination host for {known}/{total} redirects. "
        f"{counts['migration_candidate']} possible moves had both a matching earlier "
        "redirect and a shared official website listing in Wikidata."
        if known
        else "These visits did not retain destination hosts, so we cannot verify a site move."
    )
    return (
        f"Of {total} redirects to another site, {counts['policy_route']} were for robots.txt. "
        f"The {page} page redirects included {counts['page_permanent']} marked permanent "
        f"and {counts['page_temporary']} temporary. {observation} "
        f"Older snapshots show {counts['archived_rules']} policy and "
        f"{counts['archived_page']} page routes; {counts['varying_destinations']} have "
        "different recorded destinations. We never transfer scores between sites."
    )


def markdown(results):
    rules, pages = Counter(results["rules"]), Counter(results["page"])
    lines = [
        "### Where did redirects stop?",
        "",
        "One final stop per site. We observed the redirect, not access at its destination.",
        "",
        "| Reason | robots.txt | Landing page |",
        "| --- | ---: | ---: |",
    ]
    for key in sorted(rules.keys() | pages.keys(), key=lambda k: (-(rules[k] + pages[k]), k)):
        lines.append(f"| {_LABELS[key]} | {rules[key]} | {pages[key]} |")
    lines.append(f"| **Total** | {rules.total()} | {pages.total()} |")
    return "\n".join(lines)


if __name__ == "__main__":
    import json

    roster, _ = pilot_sources.crux_pilot.plan()
    targets = {t["host"]: t for t in roster}
    rows = list(map(json.loads, (pilot_sources.OUT / "panel-v2.jsonl").read_text().splitlines()))
    routes, identity = review(rows, targets)
    print(markdown(routes))
    print(identity_markdown(identity))
