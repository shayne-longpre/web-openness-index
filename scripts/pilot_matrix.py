"""Score verified pilot captures offline. Keep the landing page and selected work separate."""

import argparse
import asyncio
import json
import os
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from dataclasses import replace

from web_openness.agent_capabilities import agent_capabilities
from web_openness.article_text import MAX_DOCUMENT_CHARS
from web_openness.models import Observation
from web_openness.page_selection import select_pages
from web_openness.probes import (
    HomepageProbe,
    MetadataProbe,
    PageSignalsProbe,
    ResponseProbe,
    RobotsProbe,
)
from web_openness.probes.access_rules import page_directives
from web_openness.probes.base import ProbeContext
from web_openness.probes.provider_signals import provider_observations
from web_openness.probes.robots import policy_allows
from web_openness.probes.static_access import StaticAccessProbe
from web_openness.reader_access import reader_access
from web_openness.redirects import recovery_url
from web_openness.site_identity import distinct_sites

if __package__:
    from . import crux_pilot, pilot_followup
    from .page_quality import is_interstitial, source_quality
    from .pilot_browser import replay_key
    from .pilot_indicators import GROUPS, KEYS, MEASURED, add_browser, cell, finding, from_probe
    from .pilot_notices import notice
    from .pilot_outcomes import page_outcome, rules_outcome
    from .pilot_sources import OUT, PRIOR, primary, prior_visits
    from .replay_static_pilot import SavedVisit, _head_signals, disposition, excluded
    from .wave_report import write
else:
    import crux_pilot
    import pilot_followup
    from page_quality import is_interstitial, source_quality
    from pilot_browser import replay_key
    from pilot_indicators import GROUPS, KEYS, MEASURED, add_browser, cell, finding, from_probe
    from pilot_notices import notice
    from pilot_outcomes import page_outcome, rules_outcome
    from pilot_sources import OUT, PRIOR, primary, prior_visits
    from replay_static_pilot import SavedVisit, _head_signals, disposition, excluded
    from wave_report import write


def browser_result(url, html):
    key = replay_key(url, html) + ".json"
    for subdir in ("browser-assets", "browser"):
        path = OUT / subdir / key
        if path.is_file():
            return json.loads(path.read_bytes())
    return None


def _compact(key, obs):
    """Drop raw link targets and replace large dictionaries with bounded summaries."""
    result = from_probe(obs)
    if result["status"] not in MEASURED or not obs.value:
        return result
    value = obs.value
    if key in {
        "metadata.feeds",
        "agent.mcp",
        "agent.agent_card",
        "legal.license",
        "crawler.sitemaps",
        "agent.openapi",
    }:
        result["value"] = len(value)
    elif key == "metadata.opensearch_url":
        result["value"] = True
    elif key == "agent.interface_links":
        result["value"] = dict(
            Counter("same_site" if x["same_site"] else "external" for x in value)
        )
    elif key == "crawler.declared_path_policies":
        result["value"] = {"tokens": value["tokens"], "unmatched": value["unmatched"]}
    elif key == "crawler.bot_categories":
        result["value"] = {
            "categories": dict(Counter(value["tokens"].values())),
            "catalog_version": value["catalog_version"],
        }
    elif key == "agent.tollbit_gateway":
        result["value"] = {"basis": value["basis"], "confidence": obs.confidence.value}
        if not value["complete"]:
            result["status"] = "partial"
    return result


def complete(row, reason, status="unknown"):
    for key in KEYS:
        row["cells"].setdefault(key, cell(status, reason=reason))
    if set(row["cells"]) != set(KEYS):
        raise ValueError("unexpected pilot field")
    row["measured"] = sum(c["status"] in MEASURED for c in row["cells"].values())


async def domain_row(target, previous=None, follow=None, *, browser=browser_result):
    visit = primary(target) or previous
    review = target["review_status"]
    if not visit or not visit["requests"]:
        reason = "interrupted" if target["host"] in crux_pilot.RETIRED else review
        state = "no_receipt" if reason in {"prior_sample", "interrupted"} else "not_attempted"
        row = dict(outcome=reason, rules_outcome=state, page_outcome=state, cells={})
        complete(row, reason, "error" if reason == "interrupted" else "not_attempted")
    else:
        if review == "prior_sample" and visit["host"] != target["host"]:
            raise ValueError("previous host mismatch")
        row = await analyze(visit, follow, browser=browser)
        if follow and follow.get("dns"):
            key = "agent.tollbit_gateway"
            row["cells"][key] = _compact(key, _observation(follow["dns"]))
            row["dns_at"] = follow["dns"]["evidence"][0]["observed_at"]
        else:
            row["cells"]["agent.tollbit_gateway"] = cell("not_attempted", reason="dns_not_run")
        if work := row.get("work"):
            # The selected article is the appropriate unit for prose, not its homepage.
            row["landing_article"] = row["cells"].get("human.article_evidence")
            row["cells"]["human.article_evidence"] = {
                **work["cells"].get(
                    "human.article_evidence", cell("unknown", reason=work["outcome"])
                ),
                "source": "work",
            }
        reason = row["outcome"]
        if reason == "other_http":
            reason = "http_" + str(row["page_status"])
        elif reason == "rules_unknown":
            reason = row["rules_gap"]
        restricted = reason in {
            "http_401",
            "http_402",
            "http_403",
            "http_429",
            "http_451",
            "excluded",
            "landing_excluded",
            "challenge_or_ambiguous",
        }
        complete(row, reason, "restricted" if restricted else "unknown")
    return dict(sample=target["host"], domain=target["domain"], review=review, **row)


def _score(args):
    return asyncio.run(domain_row(*args))


def measure():
    targets, _ = crux_pilot.plan()
    previous = prior_visits(targets)
    follow = pilot_followup.load_results()
    inputs = [(t, previous.get(t["host"]), follow.get(t["host"])) for t in targets]
    with ProcessPoolExecutor(max_workers=3) as pool:
        rows = list(pool.map(_score, inputs, chunksize=5))
    if len({r["domain"] for r in rows}) != len(targets):
        raise ValueError("duplicate sample domains")
    return rows


def record(cells, observations):
    for key, obs in observations.items():
        if key in KEYS:
            cells[key] = _compact(key, obs)


def _observation(raw):
    return Observation.model_validate(raw)


def _api(cells, ctx, follow):
    if follow.get("api"):
        record(cells, {k: _observation(v) for k, v in follow["api"].items()})
    elif ctx.shared.get("openapi_candidates") == []:
        cells["agent.openapi"] = cell("no_evidence", reason="no_advertised_description")
        cells["agent.api_operations"] = cell("not_applicable", reason="no_advertised_description")
    else:
        for key in ("agent.openapi", "agent.api_operations"):
            cells[key] = cell("unknown", reason="description_unverified")


def _path_difference(ctx, job, source_quality):
    work, selection = job["work"], job.get("selection")
    if selection == "unavailable" and "tier" not in job:
        # A verified locale landing or larger capture can answer the rules question.
        # Only the original untiered selector lacked those checks.
        home = ctx.shared["homepage_response"]
        offline = select_pages(
            ctx.page_url,
            home.text,
            seed="page-v1",
            robots_tags=home.robots_tags,
            offline_comparison=True,
        )
        selection = offline.status
        work = offline.urls[0] if offline.urls else None
    if not work:
        if selection == "no_follow":
            return cell("restricted", reason="page_nofollow")
        if selection == "no_candidates":
            if source_quality == "static_text":
                return cell("not_applicable", reason="no_eligible_static_link")
            return cell("unknown", reason="insufficient_static_content")
        return cell("unknown", reason="selection_unavailable")
    policy = ctx.shared["robots_policy"]
    before, after = (set(excluded(policy, url)) for url in (ctx.page_url, work))
    return cell(
        "observed",
        {
            "new_exclusions": sorted(after - before),
            "lifted_exclusions": sorted(before - after),
            **(
                {"permitted_for_study": job["permitted"]}
                if job["work"]
                else {"comparison_only": True}
            ),
        },
    )


async def analyze(visit, follow=None, *, work=False, browser=browser_result):
    """One measurements row per URL. Disallowed paths are compared without a GET."""
    follow = follow or {}
    rows = visit["requests"]
    host = visit["host"]
    origin = "https://" + host
    url = rows[-1]["url"] if len(rows) > 1 else visit.get("denied_url", origin + "/")
    config = crux_pilot.CONFIG
    if visit["source"] == "size_recheck":
        config = replace(config, max_response_bytes=config.max_response_bytes * 2)
    ctx = ProbeContext(host, origin, config, SavedVisit(rows), target_url=url)
    rules = await RobotsProbe().collect(ctx)
    valid = "robots_policy" in ctx.shared
    response = ctx.shared["robots_response"]
    cells = {}
    result = dict(
        host=host,
        source=visit["source"],
        at=rows[-1]["at"],
        page_status=rows[-1]["status"] if len(rows) > 1 else None,
        rules_status=rows[0]["status"],
        rules_outcome=rules_outcome(response, valid),
        rules_known=valid,
        cells=cells,
    )
    if valid:
        record(cells, rules)
    else:
        cause = disposition(response)
        if cause == "other_http":
            cause = str(response.status_code)
        elif cause in {"html", "other_body"}:
            cause = "unrecognized"
        result["rules_gap"] = "rules_" + cause
        if result["rules_outcome"] == "mislabeled_policy":
            # A complete plaintext policy served as text/html can answer policy
            # questions. Never change the receipt or use this inference for a visit.
            offline = ProbeContext(host, origin, ctx.config, SavedVisit([]), target_url=url)
            _, sep, parameters = response.headers["content-type"].partition(";")
            headers = {**response.headers, "content-type": "text/plain" + sep + parameters}
            inferred = await RobotsProbe().interpret(offline, replace(response, headers=headers))
            if "robots_policy" in offline.shared:
                record(cells, inferred)
                for item in cells.values():
                    item["source"] = "mislabeled_policy"
            else:
                result["rules_outcome"] = "unrecognized"
    if len(rows) > 1:
        await HomepageProbe().collect(ctx)
        if "homepage_response" not in ctx.shared:
            raise ValueError("saved page does not match its policy")
    result["outcome"] = visit["end"]
    await score_page(ctx, result, browser=browser, follow=follow)
    result["page_outcome"] = page_outcome(ctx.shared.get("homepage_response"), result["outcome"])
    if destination := rows[-1].get("redirect_host"):
        hop = rows[-1]
        stage, path = ("rules", "/robots.txt") if len(rows) == 1 else ("page", "/")
        if not (
            hop["url"] == hop.get("final_url", origin + path) == origin + path
            and hop["status"] in {301, 302, 303, 307, 308}
            and hop.get("redirect_stop") == "different_site"
            and not hop.get("safe_redirect")
            and not hop["truncated"]
            and hop["error"] in {None, "TooManyRedirects"}
            and distinct_sites(host, destination)
        ):
            raise ValueError("invalid cross-site redirect evidence")
        if result[stage + "_outcome"] == "redirect":
            result["redirect_host"] = destination
    if visit["end"] == "landing_excluded":
        # The requested URL returned a redirect; its destination was *not* requested.
        # Check both the hop and the policy before recording that stopping reason.
        denied = visit.get("denied_url")
        if not (
            valid
            and result["page_outcome"] == "redirect"
            and not rows[-1]["truncated"]
            and rows[-1]["error"] == "TooManyRedirects"
            and denied
            and denied.startswith(origin + "/")
            and rows[-1].get("safe_redirect") == recovery_url(url, denied, expanded=True) == denied
            and not policy_allows(ctx, denied)
        ):
            raise ValueError("unverified landing exclusion")
        result.update(outcome="landing_excluded", page_outcome="excluded")
    if redirects := visit.get("redirects"):
        hops = []
        for hop, destination in zip(redirects, [*redirects[1:], rows[-1]], strict=True):
            if (
                hop["status"] not in {301, 302, 303, 307, 308}
                or hop.get("safe_redirect") != destination["url"]
            ):
                raise ValueError("inconsistent redirect chain")
            hops.append(await SavedVisit([hop]).get(hop["url"]))
        record(
            cells,
            provider_observations(
                [ctx.shared["robots_response"], *hops, ctx.shared["homepage_response"]]
            ),
        )
        result["redirect_statuses"] = [hop.status_code for hop in hops]
    if result["outcome"] == "html" and not work:
        version = follow.get("selection_version", 1)
        job = pilot_followup.candidates(ctx, version=version)
        if version >= 2:
            result["selection"] = {
                k: job.get(k) for k in ("selection", "tier", "eligible", "permitted")
            }
            result["selection"]["version"] = version
            if version == 3:
                result["selection"]["kind"] = job.get("kind")
        cells["crawler.work_policy_delta"] = _path_difference(
            ctx, job, cells["human.source_text"].get("value")
        )
        if follow.get("work"):
            if not job["permitted"] or follow["work"]["url"] != job["work"]:
                raise ValueError("follow-up is not the frozen candidate")
            result["work"] = await analyze(
                dict(
                    host=host,
                    source="followup",
                    end=follow["end"],
                    requests=[follow.get("rules") or rows[0], follow["work"]],
                ),
                work=True,
                browser=browser,
            )
    return result


async def record_declarations(ctx, cells, *, follow=None, render=None):
    """Use the same declaration checks for new pages and exact saved copies."""
    page = ctx.shared["homepage_response"]
    record(cells, await MetadataProbe().collect(ctx))
    record(cells, await PageSignalsProbe().collect(ctx))
    static = agent_capabilities(
        page.text, page.headers, source=page, max_chars=ctx.config.max_response_bytes
    )
    cells["agent.access_declarations"] = finding(
        static["discovery"], incomplete=static["incomplete"]
    )
    add_browser(cells, static, render)
    _api(cells, ctx, follow or {})


async def score_page(ctx, result, *, browser=None, follow=None):
    """Score captured evidence only; callers opt in to paired browser and API records."""
    cells = result["cells"]
    page = ctx.shared.get("homepage_response")
    outcome = disposition(page) if page else result["outcome"]
    # The frozen first wave is corrected separately, preserving its original cells.
    frozen = result.get("source") in ("crux-wave-1", *PRIOR)
    stop = notice(page, rules=False) if outcome == "html" and not frozen else None
    if outcome == "html" and (stop or is_interstitial(page.text)):
        outcome = stop or notice(page, rules=False) or "possible_interstitial"
        ctx.shared.pop("homepage_html", None)
        ctx.shared["homepage_challenged"] = True
    result["outcome"] = outcome
    response = await ResponseProbe().collect(ctx)
    for key in GROUPS["Request and delivery"]:
        if key in response and (page or key.startswith("infrastructure.")):
            cells[key] = from_probe(response[key])
    if outcome == "redirect":
        # A deliberately unfollowed redirect is a known HTTP result. The destination is not.
        cells["human.http_access_disposition"] = cell("observed", "redirect")
        cells["human.rate_limited"] = cell("observed", False)
    if page and (page.status_code == 401 or outcome == "html"):
        cells["human.login_required"] = from_probe(response["human.login_required"])
    if "robots_policy" in ctx.shared or page:
        extra = await StaticAccessProbe().collect(ctx)
        reuse = extra["crawler.reuse_declarations"]
        if outcome == "html" or reuse.value or (page and page.status_code == 402):
            cells["crawler.reuse_declarations"] = from_probe(reuse)
        if outcome != "html" and extra["agent.access_declarations"].value:
            cells["agent.access_declarations"] = cell(
                "partial", extra["agent.access_declarations"].value, "header_only"
            )
    if outcome == "truncated" and not is_interstitial(page.text):
        head = _head_signals(page) or {}
        if head.get("feed"):
            cells["metadata.feeds"] = cell("partial", 1, "at_least_one_in_complete_head")
        if head.get("directives"):
            cells["crawler.page_directives"] = cell(
                "partial", {"meta": head["directives"]}, "complete_head_only"
            )
    if outcome != "html":
        if page and page.robots_tags and outcome in {"other_http", "other_body"}:
            directives = page_directives([], page, []).value
            if directives:
                cells["crawler.page_directives"] = cell("partial", directives, "header_only")
        return

    result["html_sha256"] = page.evidence.content_sha256
    quality = source_quality(page)
    cells["human.source_text"] = (
        cell("observed", quality)
        if quality != "unknown"
        else cell("unknown", reason="ambiguous_text")
    )
    access = extra["human.article_evidence"].value
    if len(page.text) > MAX_DOCUMENT_CHARS and result.get("source"):
        # Complete, verified project receipt. Never infer from a truncated prefix.
        access = reader_access(page.text, ctx.page_url, max_chars=ctx.config.max_response_bytes)
    if access and access["prose"] != "unknown":
        cells["human.article_evidence"] = cell("observed", access)
    else:
        reason = (
            "product_not_article"
            if (access or {}).get("non_article") == "product"
            else "no_identifiable_article"
        )
        cells["human.article_evidence"] = cell("unknown", access, reason)
    render = browser(ctx.page_url, page.text) if browser else None
    await record_declarations(ctx, cells, follow=follow, render=render)
    if render:
        result["browser"] = {
            k: render[k]
            for k in (
                "mode",
                "chromium",
                "complete",
                "cached_assets",
                "asset_source",
                "error",
                "visible_text_chars",
                "blocked",
                "script_errors",
            )
            if k in render
        }


def summarize(rows):
    keys = Counter(r["domain"] for r in rows)
    if not keys or max(keys.values()) > 1 or len(set(KEYS)) != len(KEYS):
        raise ValueError("empty panel or duplicate domain/indicator")
    counts = {key: Counter(row["cells"][key]["status"] for row in rows) for key in KEYS}
    works = [row["work"] for row in rows if "work" in row]
    renders = [page["browser"] for page in [*rows, *works] if "browser" in page]
    work_checks = {
        key: Counter(r["cells"].get(key, {}).get("status", "unknown") for r in works)
        for key in KEYS
    }
    return {
        "domains": len(rows),
        "indicators": len(KEYS),
        "screen": Counter(r["review"] for r in rows),
        "outcome": Counter(r["outcome"] for r in rows),
        "rules_outcome": Counter(r["rules_outcome"] for r in rows),
        "page_outcome": Counter(r["page_outcome"] for r in rows),
        "prior_visits": sum(r["review"] == "prior_sample" and "source" in r for r in rows),
        "measured_per_site": Counter(row["measured"] for row in rows),
        "statuses": sum(counts.values(), Counter()),
        "by_indicator": counts,
        "work_by_indicator": work_checks,
        "payment_on_work_only": sum(
            r["work"]["cells"].get("human.paywall_detected", {}).get("status") == "observed"
            and r["cells"]["human.paywall_detected"]["status"] == "no_evidence"
            for r in rows
            if "work" in r
        ),
        "selected_work": Counter(r["outcome"] for r in works),
        "browser": Counter(
            b.get("error") or ("complete" if b["complete"] else "partial") for b in renders
        ),
    }


def outcome_rows(rules, pages):
    labels = {
        "parsed": "Readable policy",
        "empty": "Empty policy or comments only",
        "missing": "Not found or gone (404/410)",
        "mislabeled_policy": "Plain policy served as HTML",
        "html": "Usable HTML",
        "excluded": "Our crawler excluded by rules",
        "refused": "Forbidden (403) without a challenge marker",
        "not_acceptable": "Not acceptable (406)",
        "html_instead": "HTML instead of a policy",
        "html_challenge": "Browser challenge page (HTTP 200)",
        "html_captcha": "CAPTCHA page (HTTP 200)",
        "html_unavailable": "Explicit maintenance notice (HTTP 200)",
        "html_retired": "Page retired notice (HTTP 200)",
        "html_not_found": "Not-found message (HTTP 200)",
        "empty_unrecognized": "Empty body with unsupported content type",
        "other_body": "No usable HTML body",
        "dns_error": "DNS lookup failed",
        "local_stop": "Stopped by our safety or pacing limits",
        "no_receipt": "No matching record or interrupted",
    }
    totals = rules + pages
    for code in sorted(totals, key=lambda k: (-totals[k], k)):
        title = labels.get(code, code.replace("_", " ").capitalize())
        yield f"| {title} | {rules[code]:,} | {pages[code]:,} |"


def markdown(data):
    n, k = data["domains"], data["indicators"]
    dist = data["measured_per_site"]
    any_signal = n - dist[0]
    lines = [
        "# What we could measure · Chrome sample",
        "",
        f"**{any_signal:,} of {n:,} domains** have at least one measured check; "
        f"**{dist[k]:,}** have all {k}. A recorded gap is not a measurement.",
        "",
        f"{data['outcome']['html']} usable landing pages · "
        f"{data['selected_work']['html']} usable second pages · "
        f"{data['prior_visits']} earlier exact-host visits reused.",
        "",
        f"**{data['payment_on_work_only']} second pages** had a payment clue missing from the "
        "landing page. A clue can be a publisher declaration or markup, not a confirmed wall.",
        "",
        "Counts below are domains, not requests. The landing page is the unit except for "
        "article evidence (selected work when visited), path comparisons and domain records. "
        "The separate work record preserves its own page results.",
        "",
        "**Measured** includes a supported clue or a completed check that found none. "
        "No clue does not establish free access. **Partial** means some evidence survived "
        "an incomplete check. **N/A** requires a known missing prerequisite. "
        "Other gaps include restrictions, unclear results, skipped visits and errors.",
        "",
        "Browser results come from replaying captured HTML, not a second live visit. "
        "No tools were invoked. A missing script makes a negative tool result inconclusive.",
        "",
        "| Measured per domain | Domains |",
        "| --- | ---: |",
    ]
    for lo, hi in ((0, 0), (1, 9), (10, 19), (20, 29), (30, k - 1), (k, k)):
        label = str(lo) if lo == hi else f"{lo}-{hi}"
        lines.append(f"| {label} | {sum(dist[i] for i in range(lo, hi + 1))} |")
    lines += [
        "",
        "## What did each request return?",
        "",
        "Each column counts each domain once. A missing file (404/410) and an empty or "
        "comment-only policy mean no published exclusions at that address. "
        "Neither promises access. A refusal at the rules file says nothing about the page.",
        "",
        "Mislabeled policies were read offline only. Challenges require a recognized header. "
        "These request outcomes do not add extra checks to the 37.",
        "",
        "| Outcome | robots.txt | Landing page |",
        "| --- | ---: | ---: |",
    ]
    lines.extend(outcome_rows(data["rules_outcome"], data["page_outcome"]))
    for group, fields in GROUPS.items():
        lines += [
            "",
            f"## {group}",
            "",
            "| Question | Measured | Partial | N/A | Other gaps | Second page¹ |",
            "| --- | ---: | ---: | ---: | ---: | ---: |",
        ]
        for key, question in fields.items():
            c = data["by_indicator"][key]
            known = sum(c[s] for s in MEASURED)
            partial, na = c["partial"], c["not_applicable"]
            work = data["work_by_indicator"][key]
            second = sum(work[s] for s in MEASURED)
            if key in {"agent.tollbit_gateway", "crawler.work_policy_delta"}:
                second = "—"
            gap = n - known - partial - na
            lines.append(f"| {question} | {known} | {partial} | {na} | {gap} | {second} |")
    lines += [
        "",
        "¹ Checks completed at the selected second URL, where available. "
        "These overlap the domain results; do not add the columns.",
    ]
    return "\n".join(lines) + "\n"


def main(publish=False):
    rows = measure()
    data = summarize(rows)
    OUT.mkdir(mode=0o700, parents=True, exist_ok=True)
    write(OUT / "matrix.jsonl", "".join(json.dumps(r, sort_keys=True) + "\n" for r in rows))
    write(OUT / "counts.json", json.dumps(data, sort_keys=True, indent=2) + "\n")
    write(OUT / "coverage.md", markdown(data))
    if publish:
        write(crux_pilot.ROOT / "validation/chrome-37.md", markdown(data))
    print(json.dumps({k: v for k, v in data.items() if not k.endswith("by_indicator")}))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--publish-summary", action="store_true", help="write aggregate Markdown")
    os.umask(0o077)
    main(parser.parse_args().publish_summary)
