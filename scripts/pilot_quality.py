"""Separate the web result, browser fidelity and what the evidence can answer."""

from collections import Counter

if __package__:
    from . import pilot_browser_evidence, pilot_declarations, pilot_link_replay
    from .pilot_indicators import KEYS, MEASURED
else:
    import pilot_browser_evidence
    import pilot_declarations
    import pilot_link_replay
    from pilot_indicators import KEYS, MEASURED

DNS = "agent.tollbit_gateway"
BROWSER = set(pilot_browser_evidence.KEYS)
WORK = {"human.article_evidence", "crawler.work_policy_delta"}
STATIC = set(KEYS) - BROWSER - WORK - {DNS}
SCOPES = {"Static": STATIC, "Browser": BROWSER, "Work or link": WORK, "Public DNS": {DNS}}
SCOPE = {key: name for name, keys in SCOPES.items() for key in keys}
ACCESS = {
    "authentication_required",
    "payment_required",
    "refused",
    "forbidden",
    "not_acceptable",
    "rate_limited",
    "unavailable_for_legal_reasons",
    "challenge",
    "html_challenge",
    "html_captcha",
    "captcha",
}


def result(visit):
    """Use the first stopping point. A missing policy is not a missing page."""
    rules = visit["rules_outcome"]
    if rules == "not_attempted":
        return "unvisited"
    if rules == "no_receipt":
        return "no_receipt"
    code = visit["page_outcome"] if rules in {"parsed", "missing", "empty"} else rules
    if code == "excluded":
        return "policy"
    if code in ACCESS:
        return "access"
    if code in {"missing", "server_error", "other_client_error"}:
        return "http"
    if code in {"html_unavailable", "html_retired", "html_not_found"}:
        return "notice"
    if code in {"local_stop", "truncated", "not_attempted"}:
        return "local"
    if code in {"dns_error", "transport_error", "timeout"}:
        return "network"
    return code if code in {"html", "redirect"} else "unclear"


def _gap(key, cell, outcome):
    """Group by the missing prerequisite, not by who was at fault."""
    if key == DNS:
        return "dns"
    if outcome != "html":
        return outcome
    if key in WORK or (cell.get("reason") == "no_comparable_paragraphs"):
        return "content"
    if key in BROWSER:
        return "browser"
    return "interpretation"


def _comparison(trial, outcome, candidate):
    trial["selected"] += 1
    if outcome != "html":
        return
    trial["html"] += 1
    control = candidate.get("control")
    if not control:
        trial["unpaired"] += 1
        return
    trial["paired"] += 1
    if any(
        arm.get("error") or arm.get("visible_text_chars") is None for arm in (control, candidate)
    ):
        return
    trial["snapshots"] += 1
    trial["text_difference"] += candidate["visible_text_chars"] != control["visible_text_chars"]
    trial["more_files"] += (candidate.get("served_assets") or 0) > (
        control.get("served_assets") or 0
    )
    trial["external"] += "cross_origin" in candidate.get("incomplete_reasons", ())
    for arm, observation in (("original", control), ("expanded", candidate)):
        ok = observation.get("complete") is True
        trial[arm + "_complete"] += ok
        trial[arm + "_prose"] += ok and bool(observation.get("prose"))
        trial[arm + "_assets"] += observation.get("served_assets") or 0


def _reader_view(reader, outcome, pair):
    reader["scheduled"] += 1
    reader["html"] += outcome == "html"
    desktop = pair.get("desktop") or {}
    if not desktop or desktop.get("error") or pair.get("error"):
        if outcome == "html":
            error = pair.get("error") or desktop.get("error")
            if error == "navigation_blocked":
                reader["navigation_stop"] += 1
            elif error:
                reader["browser_failure"] += 1
            else:
                reader["no_second_view"] += 1
        return
    if not pair.get("sha256") or pair["sha256"] != desktop.get("sha256"):
        raise ValueError("desktop comparison requires identical HTML")
    reader["matched"] += 1
    reader["stable"] += desktop["settled"]
    reader["complete"] += desktop["complete"]
    reader["blocked_script"] += bool(desktop.get("blocked", {}).get("script"))
    reader["different_assets"] += pair.get("served_assets") != desktop.get("served_assets")
    reader["gates_differ"] += desktop["visible"] != pair["visible"]
    reader["gates"] += any(desktop["visible"].values())
    reader["paragraphs"] += bool(desktop["agent"]["paragraphs"])
    reader["matching_prose_views"] += bool(
        desktop["agent"]["paragraphs"]
        and desktop["agent"]["paragraphs"] == pair.get("agent", {}).get("paragraphs")
        and desktop["visible_text_chars"]
        and desktop["same_text"]
    )
    reader["tools_supported"] += desktop["webmcp"]["supported"]
    if pair["visible_text_chars"] or desktop["visible_text_chars"]:
        reader["comparable"] += 1
        reader["identical"] += desktop["same_text"]
    if (work := pair.get("desktop_work")) and not work.get("error"):
        reader["works"] += 1
        reader["works_with_paragraphs"] += bool(work["agent"]["paragraphs"])


def resolved_cells(row):
    """One visit, exact-page replays, and a separately dated DNS observation."""
    base = row["project"]
    followup = row.get("followup", {})
    visit = followup.get("measurement", base)
    cells = visit["cells"]
    if "article_replay" in row:
        cells = cells | {pilot_declarations.ARTICLE: pilot_declarations.verified_article(row)}
    if replay := row.get("declaration_replay"):
        if (
            followup
            or any(replay[k] != visit[k] for k in ("host", "at", "html_sha256"))
            or not replay["html_sha256"]
            or replay["cells"].keys() - pilot_declarations.REPLAYABLE
            or not all(pilot_declarations.confirmed(k, c) for k, c in replay["cells"].items())
            or any(cells[k]["status"] != "unknown" for k in replay["cells"])
        ):
            raise ValueError("mismatched declaration replay")
        cells = cells | replay["cells"]
    if "link_replay" in row:
        cells = cells | {pilot_link_replay.KEY: pilot_link_replay.verified_cell(row)}
    if set(cells) != set(KEYS):
        raise ValueError("incomplete indicator matrix")
    dns = row.get("public_dns", {}).get("cells", {}).get(DNS)
    if not dns:
        dns = cells[DNS] if visit.get("dns_at") else base["cells"][DNS]
    return cells | {DNS: dns}


def totals(rows):
    """One web observation per site. Only the independent DNS check can come from elsewhere."""
    counts, outcomes, gaps = Counter(), Counter(), Counter()
    modes, complete, reasons = Counter(), Counter(), Counter()
    by_check = {key: Counter() for key in KEYS}
    html_by_scope = {name: Counter() for name in SCOPES}
    trial = Counter()
    reader = Counter()
    for row in rows:
        base = row["project"]
        followup = row.get("followup", {})
        visit = followup.get("measurement", base)
        outcome = result(visit)
        if followup.get("trial"):
            _comparison(trial, outcome, followup.get("pair") or {})
        # A later slow-site completion does not change the frozen Chrome cohort.
        arm = followup.get("previous_delay", followup)
        if arm.get("reader_run"):
            _reader_view(reader, result(arm["measurement"]), arm.get("pair") or {})
        if visit.get("selection", {}).get("version") == 2:
            counts["sampled"] += 1
            counts["linked"] += visit["selection"]["selection"] == "selected"
            counts["permitted"] += bool(visit["selection"]["permitted"])
            if work := visit.get("work"):
                counts["work_requested"] += 1
                counts["work_html"] += work["outcome"] == "html"
                article = work["cells"].get("human.article_evidence", {})
                counts["work_evidence"] += article.get("status") in MEASURED
        outcomes[outcome] += 1
        counts["domains"] += 1
        counts["started"] += visit["rules_outcome"] not in {
            "not_attempted",
            "no_receipt",
            "local_stop",
        }
        if outcome == "html":
            browser = followup.get("pair") or visit.get("browser") or {}
            mode = browser.get("mode", "not_run")
            modes[mode] += 1
            if mode != "not_run" and not browser.get("error"):
                counts["visible_text"] += browser.get("visible_text_chars", 0) > 0
            if mode == "guarded_chromium" and browser.get("at"):
                counts["fresh_get"] += 1
            causes = set(browser.get("incomplete_reasons", ()))
            if browser.get("script_errors"):
                causes.add("script_error")
            if browser.get("error"):
                causes.add("document_failure")
            if browser.get("blocked", {}).keys() - {"image", "font", "media"}:
                causes.add("missing_resource")
            reasons.update(causes)
            if mode != "not_run" and browser.get("complete") is True and not causes:
                complete[mode] += 1
                counts["no_blocked_resources"] += browser.get("blocked") == {}

        cells = resolved_cells(row)
        missing = na = 0
        open_scopes = set()
        for key, cell in cells.items():
            status = cell["status"]
            if status in MEASURED:
                state = "answered"
                counts[status] += 1
            elif status == "not_applicable" and cell.get("reason"):
                state = "na"
                na += 1
            else:
                state = "open"
                missing += 1
                open_scopes.add(SCOPE[key])
                gaps[_gap(key, cell, outcome)] += 1
                if (
                    outcome == "html"
                    and key == "human.article_evidence"
                    and cell.get("reason") in {"no_identifiable_article", "product_not_article"}
                ):
                    counts[
                        "unscoped_work" if cell.get("source") == "work" else "unscoped_home"
                    ] += 1
            by_check[key][state] += 1
            if outcome == "html":
                html_by_scope[SCOPE[key]][state] += 1
        if outcome == "html":
            counts["static_complete"] += "Static" not in open_scopes
            counts["only_browser"] += open_scopes == {"Browser"}
            counts["only_work"] += open_scopes == {"Work or link"}
            counts["browser_and_work"] += open_scopes == {"Browser", "Work or link"}
        counts["not_applicable"] += na
        counts["all_applicable"] += not missing and na < len(KEYS)
        counts["all_measured"] += not missing and not na
        if outcome == "html":
            counts["html_with_na"] += na > 0
            counts["html_measured"] += len(KEYS) - na - missing
            counts["html_applicable_or_unknown"] += len(KEYS) - na
    counts["measured"] = counts["observed"] + counts["no_evidence"]
    counts["applicable_or_unknown"] = counts["domains"] * len(KEYS) - counts["not_applicable"]
    counts["complete_render"] = complete.total()
    counts["clear_stop"] = sum(outcomes[k] for k in ("policy", "access", "http", "notice"))
    counts["conclusive"] = counts["clear_stop"] + outcomes["html"]
    counts["clean"] = counts["clear_stop"] + counts["complete_render"]
    return dict(
        trial=trial,
        reader=reader,
        counts=counts,
        outcomes=outcomes,
        modes=modes,
        complete=complete,
        render_reasons=reasons,
        gaps=gaps,
        by_check=by_check,
        html_by_scope=html_by_scope,
    )
