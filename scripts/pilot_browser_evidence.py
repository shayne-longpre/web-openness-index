"""Grade what was actually seen without rewriting the pilot's frozen answer counts."""

from collections import Counter

from web_openness.playwright_worker import MARKER_SELECTORS

RUNTIME = "agent.webmcp_runtime"
INTENTS = "agent.tool_capabilities"
GATES = "human.rendered_gates"
PROSE = "crawler.browser_http_difference"
KEYS = (RUNTIME, INTENTS, GATES, PROSE)
_GRADES = ("witnessed", "corroborated", "complete")


def _usable(view):
    return not view.get("error") and view.get("outcome", "html") == "html"


def complete(view):
    """A stale success flag cannot turn a missing script into a negative."""
    return (
        view.get("complete") is True
        and _usable(view)
        and not view.get("script_errors")
        and not view.get("incomplete_reasons")
        and isinstance(view.get("blocked", {}), dict)
        and not (set(view.get("blocked", {})) - {"image", "font", "media"})
        and view.get("settled", True) is True
    )


def capabilities(counts, total):
    """Only aggregate name cues, never tool names, arguments or access rights."""
    if (
        type(total) is int
        and isinstance(counts, dict)
        and not counts.keys() - {"read", "search", "ask", "action", "unknown"}
        and all(type(n) is int and n > 0 for n in counts.values())
        and sum(counts.values()) == total
    ):
        return counts
    return None


def unsupported(view):
    w = view.get("webmcp")
    return isinstance(w, dict) and w.get("supported") is False


def runtime(view):
    """Only native enumeration can witness a registration. Zero also needs a full render."""
    w = view.get("webmcp")
    if not isinstance(w, dict):
        return None
    count = w.get("registered")
    if not _usable(view) or w.get("supported") is not True or type(count) is not int or count < 0:
        return None
    full = complete(view) and w.get("complete") is True
    if not count and (not full or w.get("capabilities")):
        return None
    result = dict(supported=True, complete=full, registered=count)
    if cues := capabilities(w.get("capabilities"), count):
        result["capabilities"] = cues
    for key in ("declarative", "scripted", "read_only"):
        if key in w:
            if type(w[key]) is not int or not 0 <= w[key] <= count:
                return None
            result[key] = w[key]
    if "declarative" in w and "scripted" in w and w["declarative"] + w["scripted"] != count:
        return None
    return result


def markers(view):
    """A positive is a visible element, not evidence it prevented reading."""
    visible = view.get("visible") or {}
    if not _usable(view) or not isinstance(visible, dict):
        return None
    found = sorted(k for k in MARKER_SELECTORS if visible.get(k) is True)
    if found or all(visible.get(k) is False for k in MARKER_SELECTORS):
        return found
    return None


def paragraphs(view):
    """A fresh GET can differ at the server. Compare its render to its own response."""
    if not _usable(view):
        return None
    own = "browser_prose" in view or "browser_region" in view
    if not own and view.get("mode") == "guarded_chromium" and view.get("same_body") is not True:
        return None
    prefix = "browser_" if own else ""
    region, prose = view.get(prefix + "region"), view.get(prefix + "prose")
    if region in ("article", "main") and prose in ("changed", "unchanged"):
        return dict(region=region, prose=prose, mode=view.get("mode"))
    return None


def _second_view(visit, view, reference):
    if reference is not None:
        if not all(
            visit.get(k) and reference.get(k) == visit[k] for k in ("host", "at", "html_sha256")
        ):
            raise ValueError("reference belongs to a different page")
        if view.get("sha256", visit["html_sha256"]) != visit["html_sha256"]:
            return {}
        other = reference
    else:
        other = view.get("desktop") or {}
        if not view.get("sha256") or view["sha256"] != other.get("sha256"):
            return {}
    return other if not other.get("error") and other.get("settled") is True else {}


def _stored_view(visit, pair):
    """Prefer a bound pair; the first offline wave retained only compact cells."""
    if pair:
        if not _usable(pair):
            return {}
        if "crawler_at" not in pair and "crawler_sha256" not in pair:
            # Early pairs have no link to a particular visit. Don't guess by domain.
            return {}
        if not (
            visit.get("at")
            and visit.get("html_sha256")
            and pair.get("crawler_at") == visit["at"]
            and pair.get("crawler_sha256") == visit["html_sha256"]
            and (pair.get("mode") != "saved_chromium" or pair.get("sha256") == visit["html_sha256"])
        ):
            raise ValueError("mismatched browser evidence")
        return pair
    view = dict(visit.get("browser") or {})
    if view.get("mode") != "offline_replay":
        return view
    cells = visit["cells"]
    if cells[RUNTIME]["status"] == "observed":
        view["webmcp"] = cells[RUNTIME]["value"]
    if cells[GATES]["status"] in {"observed", "partial"}:
        view["visible"] = {k: True for k in cells[GATES]["value"] if k in MARKER_SELECTORS}
    if cells[PROSE]["status"] in {"observed", "partial"}:
        view.update({k: cells[PROSE]["value"].get(k) for k in ("region", "prose")})
    return view


def _grade(full, corroborated):
    if full:
        return "complete"
    return "corroborated" if corroborated else "witnessed"


def _tool_grades(cells, view, second):
    """A declaration can show intent even when no native registration was seen."""
    grades = {}
    tools = runtime(view)
    forms = cells["agent.webmcp_forms"]
    form_cues = (cells[INTENTS].get("value") or {}).get("forms")
    if forms["status"] in ("observed", "partial") and capabilities(form_cues, forms.get("value")):
        grades[INTENTS] = "witnessed"
    if tools:
        other = runtime(second)
        corroborated = tools["registered"] and other and tools["registered"] == other["registered"]
        grades[RUNTIME] = _grade(tools["complete"], corroborated)
        if cues := tools.get("capabilities"):
            same = corroborated and cues == other.get("capabilities")
            grades[INTENTS] = _grade(tools["complete"], same)
        elif not tools["registered"] and forms["status"] == "no_evidence":
            grades[INTENTS] = "not_applicable"
    return grades


def assess(row, reference=None):
    """Return one grade per question. Corroboration is cue-specific, not a complete-site claim."""
    follow = row.get("followup", {})
    visit = follow.get("measurement", row["project"])
    grades = dict.fromkeys(KEYS, "unknown")
    if visit["page_outcome"] != "html":
        return grades
    view = _stored_view(visit, follow.get("pair"))
    second = _second_view(visit, view, reference)
    full = complete(view)
    grades.update(_tool_grades(visit["cells"], view, second))

    visible = markers(view)
    if (
        full
        and visible is not None
        and all(type(view["visible"].get(k)) is bool for k in MARKER_SELECTORS)
    ):
        grades[GATES] = "complete"
    elif visible:
        # Repeating a selector on unstyled HTML can expose a hidden popup twice.
        styled = complete(second) or (
            second.get("active_missing") is False and second.get("script_errors") == 0
        )
        controls = "login" not in visible or second.get("controls_checked") is True
        grades[GATES] = _grade(False, styled and controls and visible == markers(second))

    # Two fresh offline views can check prose that exceeded the live parser cap.
    # Only this question may use those views; never replace the visit's cells.
    primary = second.get("paired_prose", view)
    if comparison := paragraphs(primary):
        other = paragraphs(second)
        same = (
            other
            and primary.get("visible_text_chars", 0) > 0
            and second.get("visible_text_chars", 0) > 0
            and primary.get("settled", True) is True
            and not primary.get("script_errors")
            and (
                second.get("same_text") is True
                if reference is None
                else second.get("same_text") is not False
            )
            and second.get("paragraphs_laid_out") is True
            and not second.get("script_errors")
            and all(other[k] == comparison[k] for k in ("region", "prose"))
        )
        grades[PROSE] = _grade(full and primary is view, same)
    return grades


def summary(rows, references=None):
    """On usable HTML only. Site counts overlap; depth counts each site exactly once."""
    references = references or {}
    by_check = {
        key: Counter(dict.fromkeys([*_GRADES, "unknown", "not_applicable"], 0)) for key in KEYS
    }
    sites = Counter(dict.fromkeys([*_GRADES, "html", "any", "corroborated_or_complete"], 0))
    depth = Counter(dict.fromkeys(range(len(KEYS) + 1), 0))
    repeated = Counter(unchanged=0, changed=0, missing_files=0)
    samples = set()
    for row in rows:
        if row["sample"] in samples:
            raise ValueError("duplicate sample in browser evidence")
        samples.add(row["sample"])
        visit = row.get("followup", {}).get("measurement", row["project"])
        if visit["page_outcome"] != "html":
            continue
        reference = references.get(row["sample"])
        grades = assess(row, reference)
        if reference and grades[PROSE] == "corroborated":
            repeated[reference["prose"]] += 1
            repeated["missing_files"] += bool(reference.get("active_missing"))
        for key, grade in grades.items():
            by_check[key][grade] += 1
        seen = set(grades.values()).intersection(_GRADES)
        sites["html"] += 1
        sites.update(seen)
        sites["any"] += bool(seen)
        sites["corroborated_or_complete"] += bool(seen - {"witnessed"})
        depth[sum(g in _GRADES for g in grades.values())] += 1
    return dict(by_check=by_check, sites=sites, depth=depth, repeated=repeated)
