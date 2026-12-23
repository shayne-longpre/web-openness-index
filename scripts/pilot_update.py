"""Reconcile separate visits without manufacturing a complete visit across dates."""

import argparse
import asyncio
import json
import os
from collections import Counter
from datetime import UTC, datetime
from itertools import pairwise

if __package__:
    from . import (
        pilot_browser_benchmark,
        pilot_browser_evidence,
        pilot_corroboration,
        pilot_declarations,
        pilot_delays,
        pilot_dns,
        pilot_fidelity,
        pilot_interrupted,
        pilot_link_replay,
        pilot_matrix,
        pilot_progress,
        pilot_public,
        pilot_quality,
        pilot_reader_check,
        pilot_redirect_audit,
        pilot_redirect_recheck,
        pilot_reference,
        pilot_screen,
        pilot_size_recheck,
        pilot_stop_replay,
        pilot_tool_replay,
    )
    from . import pilot_pairs as pairs
    from . import pilot_recovery as recovery
    from .pilot_coverage import KEYS, MEASURED, OUT, read, write
    from .pilot_scorecard import markdown
else:
    import pilot_browser_benchmark
    import pilot_browser_evidence
    import pilot_corroboration
    import pilot_declarations
    import pilot_delays
    import pilot_dns
    import pilot_fidelity
    import pilot_interrupted
    import pilot_link_replay
    import pilot_matrix
    import pilot_pairs as pairs
    import pilot_progress
    import pilot_public
    import pilot_quality
    import pilot_reader_check
    import pilot_recovery as recovery
    import pilot_redirect_audit
    import pilot_redirect_recheck
    import pilot_reference
    import pilot_screen
    import pilot_size_recheck
    import pilot_stop_replay
    import pilot_tool_replay
    from pilot_coverage import KEYS, MEASURED, OUT, read, write
    from pilot_scorecard import markdown


DNS_KEY = "agent.tollbit_gateway"


def findings(row):
    return {k for k, c in row["cells"].items() if c["status"] in MEASURED}


def reader_traffic(records):
    """Measure recorded dispatches, not browser events or unsent requests."""
    visits = [r for r in records if r.get("reader_run")]
    per_site = [[datetime.fromisoformat(s) for s in r["dispatch"]] for r in visits]
    starts = sorted(stamp for site in per_site for stamp in site)
    return dict(
        requests=len(starts),
        limited=sum(r["status"].count(429) for r in visits),
        global_gap=min(((b - a).total_seconds() for a, b in pairwise(starts)), default=None),
        site_gap=min(
            ((b - a).total_seconds() for site in per_site for a, b in pairwise(site)), default=None
        ),
    )


async def updates(targets, queue, paired, reader_checks=None):
    """Only derived results go in the panel, not URLs, page bodies or response headers."""
    extra = {}
    for host, visit in pairs.sources.verified_aliases(list(targets.values())).items():
        extra[host] = dict(
            group="saved_redirect", measurement=await pairs.visit.score(targets[host], visit)
        )
    for host, result in pairs.runner.load_results(recovery.plan(), recovery.OUT).items():
        if result["end"] in {"interrupted", "opt_out"}:
            continue
        payload = pairs.sources._read(recovery.OUT / (host + ".json.gz"))
        if not payload["visits"]:
            continue
        visit = pairs.sources._visit(payload["visits"][-1], "recovery")
        extra[host] = dict(
            group=result["sources"][0], measurement=await pairs.visit.score(targets[host], visit)
        )
    for host, row in paired.items():
        if host in extra:
            raise ValueError("overlapping follow-ups")
        if row["end"] == "lost_browser_batch":
            m = dict(
                host=host,
                domain=targets[host]["domain"],
                sample=host,
                cells={},
                at=datetime.fromtimestamp(row["claimed"], UTC).isoformat(),
                source="claim_only",
                outcome="interrupted",
                rules_outcome="no_receipt",
                page_outcome="no_receipt",
            )
            pilot_matrix.complete(m, "collector_interrupted", "error")
            extra[host] = dict(group="lost_browser_batch", measurement=m)
        elif "measurement" in row:
            if row["group"] != queue[host]:
                raise ValueError("changed comparison group")
            extra[host] = {
                k: row[k]
                for k in ("group", "measurement", "pair", "stops", "rules_hops", "origin_changes")
            }
            if row.get("failures"):
                extra[host]["failures"] = row["failures"]
            if row.get("trial"):
                extra[host]["trial"] = True
            if row.get("reader_run"):
                extra[host]["reader_run"] = True
        if row.get("reader_method") and host in extra:
            extra[host]["reader_method"] = row["reader_method"]
    for host, row in (reader_checks or {}).items():
        if host in extra:
            raise ValueError("overlapping browser recheck")
        if "measurement" in row:
            extra[host] = {
                k: row[k] for k in ("group", "measurement", "pair", "stops", "reader_method")
            }
    pilot_redirect_recheck.apply(extra, targets, queue)
    pilot_interrupted.apply(extra, targets, queue)
    pilot_delays.apply(extra, targets, queue)
    pilot_size_recheck.apply(extra, targets, queue)
    return extra


def merge(panel, extra, dns=None):
    seen = set()
    for row in panel:
        host, domain = row["sample"], row["domain"]
        base = row["project"]
        if host in seen or (base["sample"], base["domain"]) != (host, domain):
            raise ValueError("unexpected original row")
        seen.add(host)
        if dns and host in dns:
            d = dns[host]
            if (
                base["review"] == "opt_out"
                or domain in pairs.NO_LIVE
                or (
                    base.get("dns_at")
                    and (
                        d.get("replaces_at") != base["dns_at"]
                        or base["cells"][DNS_KEY]["status"] != "unknown"
                    )
                )
                or d["host"] != host
                or not datetime.fromisoformat(d["at"]).tzinfo
            ):
                raise ValueError("invalid public DNS receipt")
            row = dict(row, public_dns=d)
        if match := extra.get(host):
            m = match["measurement"]
            if (
                base["review"] == "opt_out"
                or domain in pairs.NO_LIVE
                or m["domain"] != domain
                or m["sample"] != host
                or m["host"] not in {domain, "www." + domain}
                or not datetime.fromisoformat(m["at"]).tzinfo
                or set(m["cells"]) != set(KEYS)
                or m["measured"] != len(findings(m))
            ):
                raise ValueError("invalid follow-up")
            row = dict(row, followup=match)
        observed = findings(base)
        if "followup" in row:
            observed |= findings(row["followup"]["measurement"])
            if prior := (
                row["followup"].get("previous_redirect")
                or row["followup"].get("previous_delay")
                or row["followup"].get("previous_recovery")
            ):
                observed |= findings(prior["measurement"])
        if "public_dns" in row:
            observed |= findings(row["public_dns"]) & set(KEYS)
        yield dict(row, ever_measured=sorted(observed))
    if (extra.keys() | (dns or {}).keys()) - seen:
        raise ValueError("follow-up outside sample")


def totals(rows):
    counts, baseline, combined = Counter(), Counter(), Counter()
    rules, pages, groups, stops = Counter(), Counter(), Counter(), Counter()
    for row in rows:
        before = findings(row["project"])
        after = set(row["ever_measured"])
        latest = row.get("followup", {}).get("measurement", row["project"])
        rules[latest["rules_outcome"]] += 1
        pages[latest["page_outcome"]] += 1
        if latest.get("redirect_statuses"):
            counts["landing_chains"] += 1
            counts["landing_chain_html"] += latest["page_outcome"] == "html"
        counts["original_html"] += (
            row["project"].get("stop_evidence", {}).get("previous", row["project"]["page_outcome"])
            == "html"
        )
        counts["formerly_held"] += row["project"]["review"] in {"archive_only", "screened_out"}
        counts["original"] += bool(before)
        counts["domains"] += 1
        if new := row.get("followup"):
            m = new["measurement"]
            stops.update(new.get("stops", []))
            groups[new["group"]] += 1
            counts["newly_included"] += new["group"] != "lost_browser_batch" and row["project"][
                "review"
            ] in {"archive_only", "screened_out"}
            counts["redirect_to_html"] += (
                new["group"] in {"saved_redirect", "redirect", "redirect_recheck"}
                and m["outcome"] == "html"
            )
            if pair := new.get("pair"):
                fresh = pair["mode"] == "guarded_chromium"
                counts["browser_requested"] += fresh and bool(pair.get("at"))
                counts["reused"] += not fresh
                if "agent" in pair:
                    counts["independent_snapshots"] += fresh
                    counts["rendered"] += 1
                    counts["complete_render"] += pair["complete"]
                    counts["missing_script"] += bool(pair["blocked"].get("script"))
                    counts["script_error"] += bool(pair["script_errors"])
                    counts["asset_cap"] += pair["asset_requests"] == pair.get("asset_limit", 3)
                    counts["identical"] += fresh and pair["same_body"]
                    counts["tool"] += bool(pair["webmcp"]["registered"])
                    counts["marker"] += any(pair["visible"].values())
                    if prose := pair.get("browser_prose"):
                        source = "fresh" if fresh else "saved"
                        counts[f"{source}_comparable"] += 1
                        counts[f"{source}_changed"] += prose == "changed"
                        counts["partial_comparisons"] += not pair["complete"]
                    for key in ("paragraphs", "search", "ask", "forms"):
                        counts[key] += bool(pair["agent"][key])
        counts["http"] += bool(after - {DNS_KEY})
        counts["http_original"] += bool(before - {DNS_KEY})
        if dns := row.get("public_dns"):
            counts["dns"] += 1
            for key in findings(dns):
                if key.startswith("infrastructure.") and dns["cells"][key].get("value"):
                    counts[key] += 1
        baseline.update(before)
        combined.update(after)
        counts["direct"] += bool(after)
        counts["historical_only"] += not after and bool(row["coverage"]["any_dated"])
        counts["at_least_30"] += len(after) >= 30
        counts["ever_all"] += len(after) == len(KEYS)
    quality = pilot_quality.totals(rows)
    counts["full"] = quality["counts"]["all_applicable"]
    return dict(
        counts=counts,
        groups=groups,
        rules=rules,
        pages=pages,
        stops=stops,
        baseline=baseline,
        combined=combined,
        quality=quality,
    )


def original_pilot(rows, queue, extra):
    # Score the previous 50-site pilot with exactly the same definitions as today.
    previous = set(list(queue)[:50]) | {
        h
        for h, v in extra.items()
        if v["group"]
        in {
            "missing",
            "interrupted",
            "web_transport",
            "transport",
            "saved_redirect",
            "reader_recovery",
        }
    }

    def baseline(row):
        if row["sample"] not in previous:
            return {"project": row["project"]}
        original = {
            k: v
            for k, v in row.items()
            if k not in {"article_replay", "declaration_replay", "link_replay"}
        }
        if old := row.get("followup", {}).get("previous_redirect") or row.get("followup", {}).get(
            "previous_recovery"
        ):
            original["followup"] = old
        return original

    return [baseline(row) for row in rows]


def attach_recovery(extra, fresh):
    """Keep the previous navigation for historical comparisons, never as a fallback cell."""
    for host, record in fresh.items():
        if "measurement" not in record:
            continue
        old = extra.get(host)
        if (
            not old
            or old["measurement"]["source"] != "recovery"
            or old["measurement"]["at"] != record["previous_at"]
        ):
            raise ValueError("browser check does not match the recovered landing")
        extra[host] = {
            key: record[key] for key in ("group", "measurement", "pair", "stops", "reader_method")
        }
        extra[host]["previous_recovery"] = old


async def report(publish):
    targets, queue = pairs.plan()
    paired = pairs.load(queue)
    reader_checks = pilot_reader_check.load(targets, queue)
    extra = await updates(targets, queue, paired, reader_checks)
    fresh = pilot_reader_check.load_recovery(targets, queue)
    attach_recovery(extra, fresh)
    rows = list(merge(read(OUT / "panel.jsonl"), extra, pilot_dns.load()))
    if [r["sample"] for r in rows] != list(targets):
        raise ValueError("panel order or membership changed")
    replayed = await pilot_declarations.rescore(rows, targets)
    articles = await pilot_declarations.articles(rows)
    links = await pilot_link_replay.rescore(rows, targets)
    before = original_pilot(rows, queue, extra)
    # The original partial-view study has its own frozen membership.
    selected = pilot_corroboration.candidates(rows, targets.values())
    references = pilot_corroboration.load(selected)
    notices = await pilot_stop_replay.rescore(rows, targets)
    screens = await pilot_screen.apply(rows, targets)
    data = totals(rows)
    data["stop_replay"] = notices
    data["former_html_stops"] = sum(
        r["project"].get("stop_evidence", {}).get("previous") == "html" for r in rows
    )
    data["usable"] = pilot_progress.whole_panel([r for r in rows if pilot_progress.usable(r)])
    data["reader_traffic"] = reader_traffic(paired.values())
    data["reader_check"] = pilot_reader_check.summary(reader_checks)
    data["reader_recovery"] = pilot_reader_check.summary(fresh)
    data["counts"]["browser_roster"] = len(pairs.expansion(queue))
    data["articles"] = articles
    data["product_corrections"] = sum(
        r.get("article_replay", {}).get("cell", {}).get("reason") == "product_not_article"
        for r in rows
    )
    data["reference"] = pilot_reference.load()
    data["replayed"] = replayed
    data["links"] = links
    data["redirect_audit"], data["site_identity"] = pilot_redirect_audit.review(rows, targets)
    if (
        sum(c.total() for c in data["redirect_audit"].values())
        != data["quality"]["outcomes"]["redirect"]
    ):
        raise ValueError("redirect totals do not reconcile")
    data["as_of"] = (
        max(
            datetime.fromisoformat(stamp)
            for r in rows
            for stamp in (
                r.get("followup", {}).get("measurement", r["project"]).get("at"),
                r.get("public_dns", {}).get("at"),
            )
            if stamp
        )
        .astimezone(UTC)
        .strftime("%Y-%m-%d %H:%M UTC")
    )
    data["browser_evidence"] = pilot_tool_replay.summary(rows, references)
    if screens:
        data["browser_evidence"]["screens"] = screens
    if references:
        data["browser_evidence"]["eligible_views"] = len(selected)
        data["browser_evidence"]["matched_views"] = len(references)
        data["browser_evidence"]["prior_sites"] = pilot_browser_evidence.summary(rows, references)[
            "sites"
        ]
    data["previous"] = pilot_quality.totals(before)
    data["before_panel"] = pilot_progress.whole_panel(before)
    history = pilot_progress.history(OUT / "checkpoints")
    data["rounds"] = pilot_progress.series(rows, data, history)
    data["priority"] = pilot_fidelity.load_priority()
    data["reference_draw"] = pilot_browser_benchmark.markdown(rows)
    data["landing_checks"] = pilot_browser_benchmark.load_landings()
    # Finish all validation and serialization before replacing a usable report.
    summary = markdown(data) if publish else None
    public = json.dumps(pilot_public.snapshot(rows, data), indent=2) if publish else None
    payload = json.dumps(data, sort_keys=True, indent=2) + "\n"
    write(OUT / "panel-v2.jsonl", "".join(json.dumps(r, sort_keys=True) + "\n" for r in rows))
    write(OUT / "update.json", payload)
    if summary:
        write(pairs.panel.ROOT / "validation/chrome-update.md", summary)
        write(pairs.panel.ROOT / "validation/atlas-pilot.json", public + "\n")
    print(json.dumps(data["quality"]["counts"]), flush=True)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--publish-summary", action="store_true")
    os.umask(0o077)
    asyncio.run(report(cli.parse_args().publish_summary))
