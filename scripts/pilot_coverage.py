"""Join reference, project and archival evidence on the frozen panel. No network."""

import argparse
import json
import os
from collections import Counter, defaultdict
from datetime import datetime

from web_openness.site_catalog import digest

if __package__:
    from . import crux_pilot, pilot_archive, pilot_matrix, pilot_profiles
    from .pilot_indicators import GROUPS, KEYS, MEASURED
    from .pilot_sources import OUT
    from .wave_report import write
else:
    import crux_pilot
    import pilot_archive
    import pilot_matrix
    import pilot_profiles
    from pilot_indicators import GROUPS, KEYS, MEASURED
    from pilot_sources import OUT
    from wave_report import write

NA = "not_applicable"
GAPS = {"unknown", "not_attempted", "restricted", "error", "partial"}
BROWSER = {
    "agent.webmcp_runtime",
    "agent.tool_capabilities",
    "human.rendered_gates",
    "crawler.browser_http_difference",
}


def read(path):
    with path.open(encoding="utf-8") as stream:
        yield from map(json.loads, stream)


def historical(waves, targets):
    """Keep the observers and dates separate, even when the same field occurs twice."""
    allowed = {t["host"] for t in targets if t["review_status"] != "opt_out"}
    result = defaultdict(dict)
    for release, rows in waves.items():
        for row in rows:
            host = row["sample"]
            if host not in allowed or release in result[host]:
                raise ValueError("unexpected or duplicate historical host")
            for kind, item in row["captures"].items():
                if (
                    kind not in {"rules", "page"}
                    or item["kind"] != kind
                    or item["host"] != host
                    or item["release"] != release
                    or item["cells"].keys() - set(KEYS)
                ):
                    raise ValueError("archive evidence mismatch")
                if item["cells"] and (
                    item["outcome"] != "measured"
                    or not item["digest"]
                    or not datetime.fromisoformat(item[kind + "_at"]).tzinfo
                    or any(
                        c["status"] not in MEASURED | {"partial"} for c in item["cells"].values()
                    )
                ):
                    raise ValueError("unverified or undated archive evidence")
            result[host][release] = row["captures"]
    return result


def gap_group(row, key):
    """First missing prerequisite, not authorization to repeat a request."""
    outcome = row["outcome"]
    if row["review"] in {"opt_out", "screened_out", "archive_only"}:
        return "held"
    if outcome in {"prior_sample", "interrupted"}:
        return "missing_receipt"
    if key == "agent.tollbit_gateway":
        return "dns"
    if outcome == "rules_unknown":
        return "rules"
    if outcome == "redirect":
        return "redirect"
    if outcome != "html":
        return "page"
    if key in BROWSER:
        return "browser"
    if key in {"human.article_evidence", "crawler.work_policy_delta"}:
        return "work"
    return "parser"


def reconcile(targets, profiles, observations, waves, *, indexes=None):
    history = historical(waves, targets)
    seen = set()
    for t, profile, row in zip(targets, profiles, observations, strict=True):
        host, domain, review = t["host"], t["domain"], t["review_status"]
        if (
            domain in seen
            or any(
                (item["sample"], item["domain"], item["review"]) != (host, domain, review)
                for item in (profile, row)
            )
            or row.get("host", host) not in {domain, "www." + domain}
        ):
            raise ValueError("duplicate domain or mismatched panel row")
        seen.add(domain)
        cells = row["cells"]
        if set(cells) != set(KEYS) or any(
            c["status"] not in MEASURED | GAPS | {NA} or (c["status"] == NA and not c.get("reason"))
            for c in cells.values()
        ):
            raise ValueError("invalid indicator matrix")
        measured = {k for k, c in cells.items() if c["status"] in MEASURED}
        if len(measured) != row["measured"] or (
            measured
            and (
                review not in {"eligible", "prior_sample"}
                or not row.get("source")
                or not datetime.fromisoformat(row["at"]).tzinfo
            )
        ):
            raise ValueError("unsupported project measurements")
        archive = history.get(host, {})
        older = {
            k
            for wave in archive.values()
            for capture in wave.values()
            for k, c in capture["cells"].items()
            if c["status"] in MEASURED
        }
        pending = defaultdict(list)
        for key in KEYS:
            if cells[key]["status"] in GAPS:
                pending[gap_group(row, key)].append(key)
        na = sum(c["status"] == NA for c in cells.values())
        index = {
            release: records[host]
            for release, records in (indexes or {}).items()
            if host in records
        }
        if indexes is not None:
            for release, captures in archive.items():
                for kind, capture in captures.items():
                    if capture["cells"] and index.get(release, {}).get(kind) != {
                        "at": capture[kind + "_at"],
                        "status": capture[kind + "_status"],
                    }:
                        raise ValueError("archive index and capture disagree")
        yield dict(
            domain=domain,
            sample=host,
            profile=profile,
            project=row,
            archive=archive,
            archive_index=index,
            coverage=dict(
                measured=len(measured),
                not_applicable=na,
                unresolved=len(KEYS) - len(measured) - na,
                historical_only=sorted(older - measured),
                any_dated=len(measured | older),
            ),
            gaps=pending,
        )


def summarize(rows):
    profiles = [r["profile"] for r in rows]
    status = Counter(c["status"] for r in rows for c in r["project"]["cells"].values())
    missing = [r for r in rows if not r["coverage"]["any_dated"]]
    context = Counter()
    for p in profiles:
        labels = p["labels"]
        for field in ("topic", "function"):
            if labels[field]:
                context[field] += 1
        if labels["function"] and labels["topic"]:
            context["both"] += 1
            if labels["status"] == "reviewed":
                context["reviewed"] += 1
        context["country"] += int(bool(p["namespace"]["country_code"]))
        context["tld"] += int(p["namespace"]["tld_type"] != "unknown")
        context["chrome"] += int(bool(p["crux"]["rank_upper"]))
        context["tranco"] += int(p["tranco_rank"] is not None)
        context["corpus"] += int(any(v is not None for v in p["corpus"].values()))
        context["radar"] += int(p["radar"] is not None)
        context["categories"] += int(bool((p["radar"] or {}).get("categories")))
        context["disputed"] += int(
            labels.get("function_disagreement", False) or labels.get("topic_disagreement", False)
        )
        context["unresolved_conflict"] += int(labels["status"] == "conflict")
    direct = sum(bool(r["coverage"]["measured"]) for r in rows)
    by_key = {}
    for key in KEYS:
        counts = Counter(r["project"]["cells"][key]["status"] for r in rows)
        counts["historical_only"] = sum(key in r["coverage"]["historical_only"] for r in rows)
        by_key[key] = counts
    return dict(
        domains=len(rows),
        checks=len(rows) * len(KEYS),
        context=context,
        project=status,
        measured=sum(status[k] for k in MEASURED),
        by_indicator=by_key,
        complete=sum(r["coverage"]["unresolved"] == 0 for r in rows),
        project_domains=direct,
        historical_only=len(rows) - len(missing) - direct,
        historical_checks=sum(len(r["coverage"]["historical_only"]) for r in rows),
        missing=len(missing),
        missing_by_review=Counter(r["project"]["review"] for r in missing),
        index_only=sum(bool(r["archive_index"]) for r in missing),
        gap_domains=Counter(group for r in rows for group in r["gaps"]),
        gap_cells=Counter(group for r in rows for group, keys in r["gaps"].items() for _ in keys),
        browser_only=sum(set(r["gaps"]) == {"browser"} for r in rows),
        browser_and_work=sum(set(r["gaps"]) == {"browser", "work"} for r in rows),
    )


def markdown(d):
    n, total, measured = d["domains"], d["checks"], d["measured"]
    na, c = d["project"][NA], d["context"]
    actions = {
        "held": "First-wave screening. Topic alone no longer excludes a site.",
        "missing_receipt": "No matching visit or an interrupted claim. See the recovery pass.",
        "rules": "Rules unavailable or unclear. A refusal here is not a page refusal.",
        "redirect": "Unfollowed redirect. Review the destination and its separate rules.",
        "page": "No usable page. Preserve any block, challenge or response we did see.",
        "browser": "Offline browser or paragraph comparison incomplete. Check saved assets.",
        "work": "No comparable article or path. Review page selection and content extraction.",
        "dns": "No usable public domain lookup. Do not contact the gateway.",
        "parser": "Incomplete or ambiguous evidence. Inspect the saved input or declaration.",
    }
    lines = [
        "# Chrome panel · first wave",
        "",
        "[Updated coverage after recovery and browser comparisons](chrome-update.md)",
        "",
        f"**{d['complete']:,} of {n:,} domains** have answers to every applicable access check. "
        f"Our observations answer **{measured:,} of {total - na:,} applicable or unresolved "
        f"questions ({measured / (total - na):.1%})**. Another {na:,} do not apply.",
        "",
        f"- **{d['project_domains']:,}** have at least one project finding.",
        f"- **{d['historical_only']:,}** have only dated Common Crawl evidence.",
        f"- **{d['missing']:,}** have neither. For {d['index_only']:,} of these, the archive "
        "lists an HTTP status but has no usable measurement.",
        "",
        f"Archives add dated evidence for {d['historical_checks']:,} domain-question pairs. "
        "The observer and date differ. These do not fill current gaps or establish access today.",
        "",
        "[All 37 checks](chrome-37.md) · [Methods and reproduction](../docs/pilot.md)",
        "",
        "## What we know without visiting the websites",
        "",
        "| Reference information | Domains | What it means |",
        "| --- | ---: | --- |",
        f"| Domain ending | {c['tld']:,} | Registry type and public suffix, e.g. .co.uk. |",
        f"| Country tied to the ending | {c['country']:,} | Not owner or server location. |",
        f"| Chrome popularity band | {c['chrome']:,} | November 2026 bucket, not visits. |",
        f"| Tranco rank | {c['tranco']:,} | Exact name in the PY4VJ million. |",
        f"| Likely function | {c['function']:,} | What the site does, e.g. commerce. |",
        f"| Likely topic | {c['topic']:,} | What the site covers, e.g. health. |",
        f"| Both labels | {c['both']:,} | {c['reviewed']} reviewed pairs; the rest provisional. |",
        f"| Corpus counts | {c['corpus']:,} | Published subsets or samples, not model use. |",
        "",
        f"Radar returned categories for {c['categories']} of {c['radar']} checked names. "
        f"Sources disagreed on {c['disputed']} sites. For {c['unresolved_conflict']}, equally "
        "ranked sources disagreed, so the disputed field stays blank. "
        "None of this context counts as an access check.",
        "",
        "## What prevented an answer?",
        "",
        f"On {d['browser_only']} sites the only remaining gaps concern the browser. On "
        f"{d['browser_and_work']} more they concern the browser and article selection or "
        "extraction. Each unresolved check appears once; domains can have several gaps.",
        "",
        "| First missing piece | Domains | Checks |",
        "| --- | ---: | ---: |",
    ]
    for group, count in d["gap_cells"].most_common():
        lines.append(f"| {actions[group]} | {d['gap_domains'][group]:,} | {count:,} |")
    lines += [
        f"| **All unresolved** | **{n - d['complete']:,}** | **{total - na - measured:,}** |",
        "",
        "## How much does the archive add?",
        "",
        "Each row counts a domain once. Historical means we have an older answer but no "
        "project measurement for that particular question. These counts overlap across rows.",
        "",
        "| Question | Project | Historical only | Neither |",
        "| --- | ---: | ---: | ---: |",
    ]
    for group, questions in GROUPS.items():
        lines.append(f"| **{group}** | | | |")
        for key, title in questions.items():
            counts = d["by_indicator"][key]
            current = sum(counts[s] for s in MEASURED)
            old = counts["historical_only"]
            lines.append(f"| {title} | {current} | {old} | {n - current - old} |")
    lines += [
        "",
        "Neither includes not-applicable cases. See the [status table](chrome-37.md) "
        "for the breakdown. A measured result can be a completed check that found no clue.",
    ]
    return "\n".join(lines) + "\n"


def main(publish=False, rebuild=False):
    if rebuild:
        pilot_profiles.save()
        pilot_matrix.main(publish)
    targets, _ = crux_pilot.plan()
    manifest = json.loads((OUT / "profile-sources.json").read_bytes())
    profiles = OUT / "profiles.jsonl"
    if manifest["panel_sha256"] != digest(crux_pilot.SAMPLE) or manifest[
        "profiles_sha256"
    ] != digest(profiles):
        raise ValueError("profile manifest mismatch")
    waves, indexes = {}, {}
    for release in pilot_archive.RELEASES.values():
        if rebuild and (release.cache / "records").is_dir():
            pilot_archive.report(release)
        suffix = "" if release == pilot_archive.DECEMBER else "-" + release.tag
        path = OUT / f"history{suffix}.jsonl"
        if path.exists():
            waves[release.crawl] = read(path)
            indexes[release.crawl] = pilot_archive.index_outcomes(release)
    rows = list(
        reconcile(targets, read(profiles), read(OUT / "matrix.jsonl"), waves, indexes=indexes)
    )
    data = summarize(rows)
    data["archives"] = list(waves)
    write(OUT / "panel.jsonl", "".join(json.dumps(r, sort_keys=True) + "\n" for r in rows))
    write(OUT / "panel-counts.json", json.dumps(data, sort_keys=True, indent=2) + "\n")
    if publish:
        write(crux_pilot.ROOT / "validation/chrome-coverage.md", markdown(data))
    print(json.dumps({k: v for k, v in data.items() if k != "by_indicator"}))


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--rebuild", action="store_true", help="rescore local evidence offline first")
    cli.add_argument("--publish-summary", action="store_true", help="write aggregate Markdown")
    os.umask(0o077)
    args = cli.parse_args()
    main(args.publish_summary, args.rebuild)
