"""Render browser experiments separately from longitudinal coverage."""

from collections import Counter

if __package__:
    from . import pilot_browser_evidence as cues
    from . import pilot_fidelity
else:
    import pilot_browser_evidence as cues
    import pilot_fidelity


def _ratio(n, d):
    return f"{n:,}/{d:,} ({n / d:.1%})" if d else "—"


def release(data):
    c, trial = Counter(data["counts"]), Counter(data["trial"])
    static = Counter(data["html_by_scope"]["Static"])
    lines = [
        "## Is this ready to scale?",
        "",
        "| Target | Evidence | Still needed |",
        "| --- | ---: | ---: |",
    ]
    for label, n, d in (
        ("Clear web outcome on 99% of sampled domains", c["conclusive"], c["domains"]),
        (
            "99% of applicable static answers on usable pages",
            static["answered"],
            static["answered"] + static["open"],
        ),
    ):
        gap = (99 * d + 99) // 100 - n
        status = "No data" if not d else f"{gap:,} more" if gap > 0 else "Met"
        evidence = f"{n:,}/{d:,} ({n / d:.2%})" if d else "—"
        lines.append(f"| {label} | {evidence} | {status} |")
    lines.extend(
        [
            f"| Browser validation | {trial['selected']}/50 file-budget trial sites "
            "| Full live reference still needed |",
            "",
            "The gaps use current denominators. Unvisited domains and unresolved redirects do not "
            "count as clear outcomes. More answered checks do not prove the labels are correct.",
            "",
            f"**What's missing on usable pages?** Browser checks alone: {c['only_browser']}. "
            f"Article or link checks alone: {c['only_work']}. Both: {c['browser_and_work']}. "
            "Other incomplete pages also need static or DNS evidence.",
            "",
            "### Did loading more files help?",
            "",
            f"Of {trial['selected']} trial sites, {trial['html']} returned usable HTML. "
            f"We tried both settings on {trial['paired']}; **{trial['snapshots']} yielded both "
            "snapshots**. Only those matched pages count below.",
            "",
            "| Same pages, same underlying HTML | Original | Expanded |",
            "| --- | ---: | ---: |",
            f"| Files served | {trial['original_assets']} | {trial['expanded_assets']} |",
            f"| Complete renders | {trial['original_complete']} | {trial['expanded_complete']} |",
            f"| Complete prose checks | {trial['original_prose']} | {trial['expanded_prose']} |",
            "",
            f"The expanded setting served more files on {trial['more_files']} pages; "
            f"{trial['text_difference']} differed in visible text length. "
            f"Our limits blocked files from other origins on {trial['external']} expanded pages. "
            "Neither setting is an independent reference browser.",
            "",
            f"Second-generation link selector: {c['sampled']} pages evaluated, "
            f"{c['linked']} links selected, "
            f"{c['permitted']} allowed by policy, {c['work_requested']} checked, "
            f"{c['work_html']} returned usable HTML and "
            f"{c['work_evidence']} with interpretable article evidence.",
        ]
    )
    return "\n".join(lines)


def browsers(data, reference, priority=None):
    reader = Counter(data["reader"])
    lines = ["### What did ordinary Chrome show?", ""]
    if reader:
        lines.extend(
            [
                f"Of {reader['scheduled']} scheduled sites, {reader['html']} returned usable HTML "
                f"and {reader['matched']} yielded both views. The browsers share the same HTML "
                "and up to six additional requests. Chrome uses a fresh profile, default features "
                "and broader file selection. Differences cannot be attributed to Chrome alone.",
                "",
                f"- Missing pairs: navigation stops ({reader['navigation_stop']}), "
                f"browser errors ({reader['browser_failure']}), "
                f"other incomplete comparisons ({reader['no_second_view']}).",
                f"- Different numbers of files loaded: {reader['different_assets']} pairs. "
                f"Chrome lacked at least one script on {reader['blocked_script']} pages.",
                f"- Same text: {_ratio(reader['identical'], reader['comparable'])}, "
                "excluding pairs where both pages were blank.",
                f"- Pages with a notice in Chrome: {reader['gates']}. "
                f"Pairs that disagreed on notice types: {reader['gates_differ']}.",
                f"- Text and notices were stable over the final 1.25 seconds on {reader['stable']} "
                f"pages. {reader['complete']} passed all rendering checks.",
                f"- Chrome supported the tool interface on {reader['tools_supported']} pages. "
                "Unsupported does not mean a site offers no tools.",
                f"- Main-content paragraphs in Chrome: {reader['paragraphs']} landing pages "
                f"({reader['matching_prose_views']} matched on count and visible text) and "
                f"{reader['works_with_paragraphs']} of {reader['works']} linked pages. "
                "Linked pages were rendered from HTML alone.",
                "",
            ]
        )
    if reference:
        saved = Counter(reference["landing"]) + Counter(reference["work"])
        lines.append(
            f"Offline check: {saved['matched']} of {saved['attempted']} saved pages produced two "
            f"views. Text matched on {_ratio(saved['text_equal'], saved['text_comparable'])}. "
            f"Gate types matched on {_ratio(saved['gate_equal'], saved['matched'])}; "
            f"either browser saw a gate on {saved['gates_seen']} pages. Both can miss a file. "
            f"{saved['complete']} passed both rendering checks."
        )
        work = Counter(reference["work"])
        tested = work["prose_all"] + work["prose_some"] + work["prose_none"]
        if tested:
            lines.extend(
                [
                    "",
                    f"**Article text, offline.** Of {tested} matched pages with article prose "
                    "in the HTML, Chrome's rendered text contained all those paragraphs in order "
                    f"on {work['prose_all']}, some on {work['prose_some']} and none on "
                    f"{work['prose_none']}. "
                    "A preview or text behind an overlay can also match.",
                ]
            )
            if "on_screen" in work:
                lines.append(
                    f"Matching paragraphs reached the first screen on {work['on_screen']} pages. "
                    f"On {work['hit']}, at least one paragraph was the frontmost element at "
                    "its visible midpoint. No scrolling or clicking."
                )
        if priority:
            lines.extend(["", pilot_fidelity.markdown(priority)])
        elif budget := reference.get("adapter_budget"):
            b = Counter(budget)
            lines.extend(
                [
                    "",
                    f"**Tool discovery, offline.** On {b['both_supported']} stores using the same "
                    f"integration, tools registered on {b['original']} pages by default "
                    f"and {b['reserved']} with one of six slots reserved for the verified "
                    "tool script. No live requests or tool calls. This tests one integration.",
                ]
            )
    return "\n".join(lines).strip() if reader or reference else ""


def evidence(data):
    lines = []
    if saved := data.get("landing_checks"):
        c = Counter(saved["counts"])
        lines.extend(
            [
                "### How often did Chrome and the collector agree?",
                "",
                "We replayed only the original HTML. Both browsers produced views "
                f"on {c['matched']}/{saved['sites']} homepages. The rest stay in the sample.",
                "",
                "| Comparison | Matches |",
                "| --- | ---: |",
                f"| Text, excluding pairs where both were blank | "
                f"{_ratio(c['text_equal'], c['text_comparable'])} |",
                f"| Exact notice types, when either saw one | "
                f"{_ratio(c['positive_gate_equal'], c['gates_seen'])} |",
                "",
                f"Both renders passed all file checks on {c['complete']} pages. Agreement with the "
                "same missing files does not establish that a site has no barrier or tool.",
            ]
        )
    if trial := data.get("reader_check"):
        c = Counter(trial)
        lines.extend(
            [
                "",
                f"**Live check.** {c['sites']} small pages selected for their few declared files; "
                f"{c['matched']} paired snapshots, {c['complete']} complete in both browsers. "
                f"Text matched on {c['equal']}/{c['comparable']} nonblank pairs. "
                f"{c['requests']} total requests, {c['limited']} rate limits. Both browsers shared "
                "one response cache. This tests the method, not the average website.",
            ]
        )
    if trial := data.get("reader_recovery"):
        c = Counter(trial)
        lines.extend(
            [
                "",
                f"**Previously recovered pages.** On a separate sample of {c['sites']}, "
                f"{c['complete']} passed both browser checks; {c['equal']} matched on text. "
                f"{c['requests']} requests in total, {c['limited']} rate limits. "
                "The browsers shared one page and at most one reviewed stylesheet.",
            ]
        )
    return "\n".join(lines)


def confidence(stats):
    if not stats:
        return ""
    sites = stats["sites"]
    n = sites["html"]
    labels = {
        cues.GATES: "Sign-in, payment, consent or bot-check notices",
        cues.PROSE: "Paragraphs in the saved page and browser",
        cues.RUNTIME: "Tools registered in the browser",
        cues.INTENTS: "What the tools appear to do",
    }
    total = sites["corroborated_or_complete"]
    lines = [
        "## What could we verify in a browser?",
        "",
        f"On **{total:,} of {n:,} usable pages**, at least one result passed all checks "
        "or agreed across two browser views. "
        f"Another {sites['any'] - total:,} had a clue from just one view. "
        "These grades do **not** add answers to the coverage tables.",
        "",
        "| Question | Complete | Two views agree | One view only | Unknown | N/A |",
        "| --- | ---: | ---: | ---: | ---: | ---: |",
    ]
    for key, label in labels.items():
        counts = stats["by_check"][key]
        grades = ("complete", "corroborated", "witnessed", "unknown", "not_applicable")
        values = [counts[k] for k in grades]
        if any(type(v) is not int or v < 0 for v in values) or sum(values) != n:
            raise ValueError("browser grades do not partition usable pages")
        lines.append(f"| {label} | " + " | ".join(f"{v:,}" for v in values) + " |")
    lines.extend(
        [
            "",
            "Each page counts once per row. **Complete** includes a checked absence. "
            "**Two views** means Chrome and the collector agreed on that clue using the same HTML. "
            "They can both miss a script. A notice need not block reading, and a tool name "
            "does not prove a visitor can use it.",
        ]
    )
    if prior := stats.get("prior_sites"):
        repeated = stats["repeated"]
        lines.extend(
            [
                "",
                f"The first Chrome replay produced {stats['matched_views']} stable views from "
                f"{stats['eligible_views']} eligible saved pages. "
                f"On the current panel, **{prior['corroborated_or_complete']}** sites met the "
                f"browser threshold before the extra paragraph and tool checks, **{total}** after. "
                "This comparison measures the method, not a change in website behavior.",
                "",
                f"Repeated paragraph results: {repeated['unchanged']} unchanged, "
                f"{repeated['changed']} changed. Chrome lacked scripts or other active files on "
                f"{repeated['missing_files']} of those pages. "
                "Unchanged here does not mean a fully loaded page would look the same.",
            ]
        )
    if large := stats.get("large_pages"):
        lines.extend(
            [
                "",
                f"**Long pages.** On {large['eligible']} larger documents, "
                f"{large['paired']} yielded two views. {large['corroborated']} contributed "
                "to the repeated paragraph count above. Both parsers need comparable regions "
                "and the reference browser must lay out the text.",
            ]
        )
    if prose := stats.get("prose_check"):
        a, w = prose["landings"], prose["works"]
        lines.extend(
            [
                "",
                f"**Additional landings.** {a['paired']} stable pairs from {a['eligible']} other "
                f"pages; {a['corroborated']} met the paragraph checks.",
                "",
                f"**Linked pages.** Of {w['total']} saved pages, {w['eligible']} "
                f"had comparable paragraphs. {w['paired']} gave stable pairs, {w['corroborated']} "
                f"passed the comparison ({w['unchanged']} unchanged, {w['changed']} changed). "
                f"Changes lost with scripts disabled: {w['unchanged_without_scripts']}. "
                f"On {w['frontmost']}, both first screens showed some paragraph text. "
                f"{w['missing_files']} lacked active files.",
            ]
        )
        if "additional" in w:
            lines.extend(
                [
                    "",
                    f"Of those matches, {w['current']} still belong to current visits. "
                    f"They add {w['additional']} distinct sites to the {total} above: "
                    f"**{total + w['additional']} of {n}** have a checked finding on a landing "
                    "or linked page. No linked result fills a landing-page gap.",
                ]
            )
    if screen := stats.get("screens"):
        lines.extend(
            [
                "",
                f"**First screen.** Of {screen['attempted']} current HTML-only replays, "
                f"{screen['frontmost'] + screen['text_only']} had matching nonblank text. "
                f"On {screen['frontmost']} the same text passed a first-screen position check. "
                f"Blank: {screen['blank']}; different: {screen['different']}; unstable: "
                f"{screen['unstable']}; failed: {screen['failed']}. "
                f"Recovered: {screen['recovered']} "
                "previously missing views. Menus count here. This is not a test of article access.",
            ]
        )
    if tools := stats.get("tool_check"):
        lines.extend(
            [
                "",
                f"**Experimental WebMCP.** Chrome with tool support explicitly enabled "
                f"confirmed registrations on {tools['corroborated']} of {tools['eligible']} "
                f"pages with earlier positive results. On {tools['withheld_zero']} pages "
                "the registrations disappeared when the verified script was withheld. "
                f"Distinct scripts: {tools['distinct_adapters']}. This tests discovery, "
                "not ordinary browser support. No tool was invoked.",
            ]
        )
    return "\n".join(lines)
