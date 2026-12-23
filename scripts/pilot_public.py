"""Publish counts, not visits. The Atlas can then be rebuilt without private data."""

from collections import Counter

from web_openness.probes.access_rules import PANEL

if __package__:
    from . import pilot_progress as progress
    from . import pilot_quality as quality
    from .pilot_indicators import GROUPS, KEYS, MEASURED
else:
    import pilot_progress as progress
    import pilot_quality as quality
    from pilot_indicators import GROUPS, KEYS, MEASURED


def crawler_counts(policies):
    """One vote per site per purpose, not one per bot or one per rule."""
    result = {k: Counter(none=0, some=0, all=0) for k in PANEL}
    for policy in policies:
        if set(policy) != set(PANEL):
            raise ValueError("missing purpose group")
        for key, names in PANEL.items():
            group = policy[key]
            allowed, excluded = group["allowed"], group["disallowed"]
            if group["total"] != len(names) or sorted(allowed + excluded) != sorted(names):
                raise ValueError("different bot panel")
            result[key]["none" if not excluded else "some" if allowed else "all"] += 1
    return result


def _browser_counts(stats, complete, usable):
    """Allow only known aggregate fields, even when a replay adds diagnostics."""

    def select(source, *keys):
        counts = {key: source.get(key, 0) for key in keys}
        if any(type(n) is not int or n < 0 for n in counts.values()):
            raise ValueError("invalid browser count")
        return counts

    grades = {
        key: select(
            stats["by_check"][key],
            "witnessed",
            "corroborated",
            "complete",
            "unknown",
            "not_applicable",
        )
        for key in sorted(quality.BROWSER)
    }
    checked = stats["sites"]["corroborated_or_complete"]
    if any(sum(group.values()) != usable for group in grades.values()) or any(
        type(n) is not int or not 0 <= n <= usable for n in (checked, complete)
    ):
        raise ValueError("browser counts disagree with usable pages")
    screens = select(
        stats.get("screens", {}),
        "attempted",
        "frontmost",
        "text_only",
        "blank",
        "different",
        "failed",
        "unstable",
        "recovered",
    )
    works = select(
        stats.get("prose_check", {}).get("works", {}),
        "total",
        "eligible",
        "paired",
        "corroborated",
        "changed",
        "unchanged",
        "unchanged_without_scripts",
        "frontmost",
        "missing_files",
        "current",
        "additional",
    )
    if (
        sum(
            screens[k]
            for k in ("frontmost", "text_only", "blank", "different", "failed", "unstable")
        )
        != screens["attempted"]
        or not screens["recovered"] <= screens["attempted"] <= usable
        or not works["additional"]
        <= works["current"]
        <= works["corroborated"]
        <= works["paired"]
        <= works["eligible"]
        <= works["total"]
        or works["unchanged"] + works["changed"] != works["corroborated"]
        or works["unchanged_without_scripts"] > works["changed"]
        or max(works["frontmost"], works["missing_files"]) > works["corroborated"]
        or checked + works["additional"] > usable
    ):
        raise ValueError("inconsistent browser comparison counts")
    return dict(
        screens=screens,
        works=works,
        complete=complete,
        checked=checked,
        grades=grades,
        repeated=select(stats["repeated"], "unchanged", "changed", "missing_files"),
        tools=select(
            stats["tool_check"],
            "eligible",
            "stock_sites",
            "stable",
            "withheld_zero",
            "missing_files",
            "corroborated",
            "intents",
            "distinct_adapters",
        )
        if "tool_check" in stats
        else {},
    )


def snapshot(rows, data):
    latest = data["rounds"][-1]
    fixed = set(latest["fixed"])
    policies = []
    na = {key: Counter() for key in KEYS}
    for i, row in enumerate(rows):
        cells = quality.resolved_cells(row)
        policy = cells["crawler.purpose_policies"]
        if policy["status"] in MEASURED:
            policies.append(policy["value"])
        for key, cell in cells.items():
            if cell["status"] == "not_applicable" and cell.get("reason"):
                na[key]["panel"] += 1
                na[key]["fixed"] += i in fixed
                na[key]["usable"] += progress.usable(row)

    groups = dict(panel=latest["panel"], fixed=latest["pages"], usable=data["usable"])
    counts = data["quality"]["counts"]
    html = data["quality"]["outcomes"]["html"]
    if (
        groups["panel"] != progress.whole_panel(rows)
        or groups["fixed"] != progress.whole_panel([r for i, r in enumerate(rows) if i in fixed])
        or groups["usable"] != progress.whole_panel([r for r in rows if progress.usable(r)])
        or groups["usable"]["sites"] != html
        or counts["conclusive"] != html + counts["clear_stop"]
        or not html <= counts["conclusive"] <= len(rows)
    ):
        raise ValueError("publication panel mismatch")
    outcomes = data["quality"]["outcomes"]
    reasons = {
        k: outcomes.get(k, 0)
        for k in (
            "policy",
            "access",
            "http",
            "notice",
            "redirect",
            "local",
            "network",
            "unclear",
            "unvisited",
            "no_receipt",
        )
    }
    if sum(reasons.values()) + html != len(rows):
        raise ValueError("unrecognized outcome")
    indicators = []
    for name, fields in GROUPS.items():
        for key, question in fields.items():
            breakdown = {}
            for scope, group in groups.items():
                answered = group["answered"][key]
                if not 0 <= answered <= group["sites"] - na[key][scope]:
                    raise ValueError("invalid coverage partition")
                breakdown[scope] = dict(answered=answered, na=na[key][scope])
            indicators.append(
                dict(
                    key=key,
                    question=question,
                    group=name,
                    core=key in progress.CORE,
                    coverage=breakdown,
                )
            )
    return dict(
        as_of=data["as_of"],
        groups={k: dict(sites=v["sites"], core=v["core"]) for k, v in groups.items()},
        indicators=indicators,
        outcomes=dict(
            html=html, stops=counts["clear_stop"], unresolved=len(rows) - counts["conclusive"]
        ),
        reasons=reasons,
        rules=dict(sites=len(policies), counts=crawler_counts(policies)),
        browser=_browser_counts(data["browser_evidence"], counts["complete_render"], html),
        rounds=[
            dict(
                label=r["label"],
                clear=r["counts"]["conclusive"],
                universal=progress.at_least(r["pages"], 100),
                answers=r["counts"]["measured"],
            )
            for r in data["rounds"]
        ],
    )
