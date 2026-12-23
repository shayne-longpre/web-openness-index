"""Present pilot measurements. No collection, recomputation or file writes."""

from collections import Counter

if __package__:
    from . import pilot_matrix, pilot_redirect_audit
    from .pilot_experiments import _ratio, browsers, confidence, evidence, release
    from .pilot_indicators import GROUPS, KEYS
    from .pilot_progress import CORE, at_least
    from .pilot_quality import SCOPES
else:
    import pilot_matrix
    import pilot_redirect_audit
    from pilot_experiments import _ratio, browsers, confidence, evidence, release
    from pilot_indicators import GROUPS, KEYS
    from pilot_progress import CORE, at_least
    from pilot_quality import SCOPES


def _metrics(data):
    c = Counter(data["counts"]) + Counter(data["outcomes"])
    return {
        "Web checks started / sample": (c["started"], c["domains"]),
        "Clear web outcomes / sample": (c["conclusive"], c["domains"]),
        "Clear web outcomes / started": (c["conclusive"], c["started"]),
        "**Clean collection / started**": (c["clean"], c["started"]),
        "Usable pages / started": (c["html"], c["started"]),
        "All applicable static checks / usable pages": (c["static_complete"], c["html"]),
        "Browser displayed text / usable pages": (c["visible_text"], c["html"]),
        "Complete renders / usable pages": (c["complete_render"], c["html"]),
        "Questions answered on usable pages": (c["html_measured"], c["html_applicable_or_unknown"]),
        "Answers / all possible site-question pairs": (c["measured"], len(KEYS) * c["domains"]),
        "Questions answered across the sample": (c["measured"], c["applicable_or_unknown"]),
        "Sites with every applicable answer": (c["all_applicable"], c["domains"]),
        f"Sites with all {len(KEYS)} measured": (c["all_measured"], c["domains"]),
    }


def collection(data, previous=None, last=None):
    c, o = Counter(data["counts"]), Counter(data["outcomes"])
    modes = Counter(data["modes"])
    gaps = Counter(data["gaps"])
    columns = {}
    if previous:
        columns["Before expansion"] = _metrics(previous)
    if last:
        columns[last["label"]] = _metrics(last)
    columns["Now" if previous or last else "Result"] = _metrics(data)
    table = ["| Check | " + " | ".join(columns) + " |", "| --- |" + " ---: |" * len(columns)]
    for label in _metrics(data):
        values = " | ".join(_ratio(*col[label]) for col in columns.values())
        table.append(f"| {label} | {values} |")
    breakdown = []
    for name, keys in SCOPES.items():
        checks = Counter(data["html_by_scope"][name])
        coverage = _ratio(checks["answered"], checks["answered"] + checks["open"])
        breakdown.append(
            f"| {name} ({len(keys)}) | {coverage} | {checks['open']:,} | {checks['na']:,} |"
        )
    return "\n".join(
        [
            "## Did collection work?",
            "",
            "One result per site: the follow-up if available, otherwise the original. "
            "DNS is separate. A refusal is a clear response, not a successful page load.",
            "",
            *table,
            "",
            f"Clean collection counts complete renders ({c['complete_render']}) and clear stops "
            f"({c['clear_stop']}: {o['policy']} policy exclusions, "
            f"{o['access']} access responses such as refusals or challenges, "
            f"{o['http']} other HTTP errors and {o['notice']} explicit service notices). "
            "Pages without a complete render count as clear web responses only. "
            "Neither measure means every question was answered.",
            "",
            f"Unresolved: {o['redirect']} redirects, {o['local']} collector stops or size limits, "
            f"{o['network']} connection or DNS failures and {o['unclear']} unclear responses. "
            f"{o['unvisited']} not attempted; {o['no_receipt']} without a usable visit record.",
            "",
            f"Browser: {modes['guarded_chromium']} independent attempts, "
            f"{modes['saved_chromium']} saved pages with limited resource loading, "
            f"{modes['offline_replay']} offline replays and {modes['not_run']} not run. "
            "Displayed text can include a menu or a notice; it does not prove article access. "
            "The rendering check tolerates missing images, fonts and media. "
            f"Of the {c['complete_render']} that passed, {c['no_blocked_resources']} "
            "recorded no blocked resources at all. Neither proves a reader saw the same thing.",
            "",
            f"Answers include {c['observed']:,} observations and {c['no_evidence']:,} completed "
            f"checks with no matching clue. We exclude {c['not_applicable']:,} documented "
            "non-applicable questions, not restrictions, partial results or unknowns.",
            "",
            "### Which questions can we answer on usable pages?",
            "",
            "| Check type (per site) | Answered / possible | Open | Not applicable |",
            "| --- | ---: | ---: | ---: |",
            *breakdown,
            "",
            f"On {c['html_with_na']} of {o['html']} usable pages, at least one question did "
            "not apply. For example, without an advertised API description there are no listed "
            "operations to classify. A site can have every applicable answer without all "
            f"{len(KEYS)} measured.",
            "",
            "Static checks use the rules, landing response and advertised interfaces. "
            "A browser cannot compare paragraphs if there is no comparable text. "
            f"Across the whole sample, {gaps['dns']:,} public DNS checks remain open.",
            "",
            "We could not identify one article to measure on "
            f"{c['unscoped_home']} landing pages and {c['unscoped_work']} linked pages. "
            "A store or forum may not have a conventional article. This is not a paywall finding.",
        ]
    )


def progress_table(rounds, before):
    panel = rounds[-1]["panel"]
    pages = rounds[-1]["pages"]

    def line(label, group):
        rates = " | ".join(str(at_least(group, p)) for p in (99, 95, 75, 50))
        return (
            f"| {label} | **{at_least(group, 100)}/{len(KEYS)}** | {rates} | "
            f"{group['core']:,}/{group['sites']:,} |"
        )

    header = [
        "| Round | Every site | ≥99% | ≥95% | ≥75% | ≥50% | Sites with all 10 core answers |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    return "\n".join(
        [
            "## How many indicators have an answer on every site?",
            "",
            f"**All {panel['sites']:,} domains.** Each column counts questions, not sites, "
            "except the last. A finding or a completed check with no matching clue counts. "
            "Partial checks, unknowns, inapplicable questions and archive copies do not.",
            "",
            *header,
            line("Before expansion", before),
            *(line(r["label"], r["panel"]) for r in rounds),
            "",
            f"**Same {pages['sites']:,} usable pages.** These sites returned HTML in the first "
            "saved round. We keep them in this group even if a later visit fails.",
            "",
            *header,
            *(line(r["label"], r["pages"]) for r in rounds),
            "",
            "The ten **core** questions below screen for access barriers, crawler permissions, "
            "reuse and agent interfaces. An answer is evidence about a specific clue, "
            "not proof that a person or bot could read the site.",
        ]
    )


def indicator_table(data, last):
    current = data["rounds"][-1]
    pages, panel = current["pages"], current["panel"]
    usable = data["usable"]
    prior = f" {last['label']} |" if last else ""
    lines = [
        "## Coverage by question",
        "",
        "Bold = core. **Now + N/A + Open** covers the full panel. N/A means a prerequisite "
        "was demonstrably absent. Open includes checks hidden behind a refusal. "
        "Same keeps the original usable sites; Usable counts those returning a page now. "
        "Ever counts answers from any direct visit.",
        "",
        f"| Question | Before expansion |{prior} Now / {panel['sites']:,} | N/A | Open | "
        f"Same {pages['sites']:,} | Usable / {usable['sites']:,} | Ever |",
        "| --- |" + " ---: |" * (8 if last else 7),
    ]
    for name, questions in GROUPS.items():
        lines.append(f"| **{name}** |" + " |" * (8 if last else 7))
        for key, label in questions.items():
            cells = Counter(data["quality"]["by_check"][key])
            question = f"**{label}**" if key in CORE else label
            before = data["before_panel"]["answered"][key]
            old = f" {last['panel']['answered'][key]:,} |" if last else ""
            lines.append(
                f"| {question} | {before:,} |{old} {cells['answered']:,} | "
                f"{cells['na']:,} | {cells['open']:,} | {pages['answered'][key]:,} | "
                f"{usable['answered'][key]:,} | {data['combined'].get(key, 0):,} |"
            )
    return "\n".join(lines)


def current_coverage(data):
    usable = data.get("usable")
    if not usable:
        return ""
    size = usable["sites"]
    complete = at_least(usable, 100)
    lines = [
        f"**Current usable pages: {complete}/{len(KEYS)} questions answered on all {size}.** "
        f"{usable['core']} have all ten core answers. The fixed comparison above does not "
        "change membership when we recover another page."
    ]
    if size_checks := data["groups"].get("size_recheck"):
        lines.append(
            f"We rechecked {size_checks} pages that exceeded the original size limit. "
            "Each visit started with new crawler rules and allowed one page request."
        )
    if notices := data.get("stop_replay"):
        lines.append(
            f"On {sum(notices.values())} saved responses, the server returned HTTP 200 "
            "but the text explicitly reported a challenge or service interruption. "
            "These count as clear stops, never as access to the requested content. "
            f"Of those, {data.get('former_html_stops', 0)} had been counted as usable pages."
        )
    return "\n\n".join(lines)


def changes(data, last):
    if not last:
        return ""
    a = last["counts"]["measured"]
    b = data["quality"]["counts"]["measured"]
    current = data["rounds"][-1]["panel"]["answered"]
    prior = last["panel"]["answered"]
    shifts = []
    for name, fields in SCOPES.items():
        delta = sum(current[k] - prior[k] for k in fields)
        if delta:
            shifts.append(f"{name}: {delta:+,}")
    if not shifts and current == prior:
        return (
            f"**Since {last['label']}: no change** in coverage for any of the "
            f"{len(KEYS)} questions ({b:,} answers)."
        )
    detail = "; ".join(shifts) or "No net change by check type"
    return (
        f"**Since {last['label']}: {b - a:+,} answers** on the fixed panel "
        f"({a:,} → {b:,}). {detail}."
    )


def markdown(data):
    c, g = Counter(data["counts"]), Counter(data["groups"])
    base, combined = data["baseline"], data["combined"]
    rules, pages = Counter(data["rules"]), Counter(data["pages"])
    transport = g["transport"] + g["web_transport"] + g["connection"]
    reasons = Counter(data["quality"]["render_reasons"])
    n, o = Counter(data["quality"]["counts"]), Counter(data["quality"]["outcomes"])
    traffic = data.get("reader_traffic")
    pacing = ""
    if traffic and traffic["site_gap"] is not None:
        pacing = (
            f"Chrome comparison: {traffic['requests']} recorded web requests, "
            f"{traffic['limited']} rate-limit responses (429). Shortest recorded gaps: "
            f"{traffic['global_gap']:.2f} seconds overall and {traffic['site_gap']:.2f} "
            "seconds within a site. Local browser events do not count.\n"
        )
    rounds = data.get("rounds", [])
    last = rounds[-2] if len(rounds) > 1 else None
    lines = [
        "# Web openness · collection scorecard",
        "",
        "Latest evidence: " + data.get("as_of", "undated") + ".",
        "",
        f"**{n['started']:,} of {n['domains']:,} sites checked.** "
        f"{o['html']:,} returned usable pages, {n['clear_stop']:,} gave a clear stop and "
        f"{n['started'] - n['conclusive']:,} checks were inconclusive. "
        f"Not yet visited: {o['unvisited']}. Missing visit records: {o['no_receipt']}.",
        "",
        f"**{n['static_complete']:,} of {o['html']:,} usable pages** answered every applicable "
        f"static question. {n['all_applicable']:,} sites answered every applicable question "
        "including browser and linked-page checks.",
        "",
        progress_table(rounds, data["before_panel"]) if rounds else "",
        "",
        changes(data, last),
        "",
        current_coverage(data),
        "",
        collection(data["quality"], data.get("previous"), last),
        "",
        confidence(data.get("browser_evidence")),
        "",
        indicator_table(data, last) if rounds else "",
        "",
        "<details><summary>Collection methods, experiments and recovery details</summary>",
        "",
        release(data["quality"]),
        "",
        browsers(data["quality"], data.get("reference"), data.get("priority")),
        "",
        data.get("reference_draw", ""),
        "",
        evidence(data),
        "",
        pacing,
        "## What has changed since the first wave?",
        "",
        f"- Rechecking saved page copies resolved {sum(data.get('replayed', {}).values())} "
        "static checks, including inapplicable follow-ups. No payment clue does not "
        "mean free access.",
        f"- Rechecking selected pages found {data.get('articles', 0)} additional articles. "
        f"Removed {data.get('product_corrections', 0)} product descriptions from article counts. "
        "Substantial prose can still be a preview.",
        f"- Sites with any direct measurement, including DNS: {c['original']} → {c['direct']:,}.",
        f"- At least one web response finding, excluding DNS: {c['http_original']} → {c['http']}.",
        f"- Usable landing pages: {c['original_html']} → {o['html']}.",
        f"- Only dated archive evidence: {c['historical_only']}. Neither source: "
        f"{c['domains'] - c['direct'] - c['historical_only']}. Archives never count as current.",
        f"- New public DNS checks: {c['dns']}. These identified "
        f"a DNS provider on {c['infrastructure.dns_provider']} sites and "
        f"a delivery network on {c['infrastructure.edge_provider']}. "
        "A provider clue does not establish blocking.",
        f"- Across visits, {c['at_least_30']} domains have at least 30 checks measured; "
        f"{c['ever_all']} have all 37. Each domain-question pair counts once: "
        f"{sum(base.values()):,} → {sum(combined.values()):,} "
        f"of {c['domains'] * len(KEYS):,} possible "
        "pairs. This fixed denominator includes questions that may not apply.",
        "",
        "## Who was checked?",
        "",
        f"Earlier browser interruptions: {g['interruption_recovery']} recovered, "
        f"{g['lost_browser_batch']} still without receipts. "
        f"New checks after waiting for site-requested delays: {g['delay_recovery']}.",
        "",
        f"We made one new attempt for {g['interrupted']} interrupted visits, {g['missing']} "
        f"missing exact addresses and {transport} failed connections. We also recovered "
        f"{g['saved_redirect']} existing redirect chains without another request.",
        "",
        f"The browser pilot selected {c['browser_roster']} sites, including comparison visits "
        "and interruptions. Across all follow-ups, "
        f"{c['newly_included']} sites were previously screened out. "
        "These are deliberately difficult cases, not a representative sample.",
        f"Of the {g['redirect'] + g['saved_redirect'] + g['redirect_recheck']} "
        f"redirect cases ({g['redirect_recheck']} new rechecks) reviewed live or from "
        f"saved responses, {c['redirect_to_html']} yielded usable pages.",
        "",
        "## What came back across the full sample?",
        "",
        "One row per domain in each column, using the follow-up when available. "
        f"Of {c['domains'] - rules['not_attempted'] - rules['no_receipt']} rules checks, "
        f"{rules['missing']} files were missing and {rules['empty']} empty or comments only. "
        "Those are findings, not failed checks. "
        "Neither a refusal nor an unreadable policy is a finding about the unseen page.",
        "",
        "| Outcome | robots.txt | Landing page |",
        "| --- | ---: | ---: |",
        *pilot_matrix.outcome_rows(rules, pages),
        "",
        f"On {c['landing_chains']} sites we followed at least one verified page redirect "
        f"on the landing host. {c['landing_chain_html']} yielded usable HTML. This excludes "
        "rules-only and host-only moves and is not a count of retries.",
        "",
        pilot_redirect_audit.markdown(data["redirect_audit"]) if "redirect_audit" in data else "",
        "",
        pilot_redirect_audit.identity_markdown(data.get("site_identity")),
        "",
        "## What did the browser see?",
        "",
        f"On follow-up, Chromium requested {c['browser_requested']} independent copies "
        f"and reused {c['reused']} verified pages. {c['rendered']} yielded a browser snapshot; "
        f"{c['complete_render']} met the full rendering checks. The browser used an identified "
        "research client, not a personal browser or a commercial crawler.",
        "",
        f"On {c['missing_script']} snapshots at least one script was unavailable. "
        f"{c['asset_cap']} reached their file limit; "
        f"{c['script_error']} reported script errors. "
        "These overlap. A partial render cannot demonstrate the absence of a barrier or tool.",
        "",
        f"Across all browser observations, {reasons['cross_origin']} requested assets on "
        f"another origin, {reasons['asset_budget']} needed more files than allowed and "
        f"{reasons['undeclared_asset']} requested scripts or styles not approved from the page. "
        "These are study limitations. A script error on its own has no known cause.",
        "",
        f"Of {c['independent_snapshots']} independent browser snapshots, "
        f"{c['identical']} received the same HTML bytes as the crawler. "
        "A byte difference alone does not explain why.",
        "",
        "Comparing each browser copy with its own rendered text, paragraphs changed on "
        f"{c['fresh_changed']} of {c['fresh_comparable']} comparable fresh pages and "
        f"{c['saved_changed']} of {c['saved_comparable']} comparable saved pages. "
        f"Partial comparisons: {c['partial_comparisons']}. They are not verified results.",
        "",
        f"Visible clues: {c['paragraphs']} pages with main-content paragraphs, {c['forms']} "
        f"with forms, {c['search']} with search, {c['ask']} with an Ask field, "
        f"{c['marker']} with gate markers and {c['tool']} with registered tools. "
        "These are lower bounds. No forms were submitted or tools invoked.",
        "",
        "</details>",
    ]
    lines += ["", "[Original outcomes](chrome-37.md) · [Methods](../docs/pilot.md)"]
    return "\n".join(lines) + "\n"
