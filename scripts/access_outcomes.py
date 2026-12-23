"""Offline replay of the exact response that stopped a visit; no raw content in reports."""

import asyncio
import gzip
import json
import os
import re
from collections import Counter
from pathlib import Path

from web_openness.domain_labels import load_labels
from web_openness.domains import canonical_hostname
from web_openness.homepage_labels import homepage_evidence
from web_openness.probes.provider_signals import challenge_actions, provider_observations
from web_openness.probes.robots import _looks_like_robots, parse_robots
from web_openness.redirects import recovery_url

if __package__:
    from .page_quality import source_quality
    from .replay_static_pilot import CONFIG, SavedVisit, disposition
    from .wave_report import compare, write
else:
    from page_quality import source_quality
    from replay_static_pilot import CONFIG, SavedVisit, disposition
    from wave_report import compare, write

EXCLUSIONS = {"excluded", "landing_excluded"}
REVIEW = EXCLUSIONS | {"http_403", "challenge_or_ambiguous", "unrecognized"}


def _excluded_url(visits, result, root):
    """The policy may have disallowed a landing path, not the root."""
    last = visits[-1]
    if "denied_url" in last:
        url = last["denied_url"]
    elif last["end"] == "landing_excluded":
        url = last["requests"][-1].get("safe_redirect")
    elif len(visits) > 1:
        url = visits[-2]["requests"][-1].get("safe_redirect")
        if url == root + "robots.txt":
            url = root
    else:
        url = result.get("entry", root)
    if not url or not url.startswith(root) or (url != root and recovery_url(root, url) != url):
        raise ValueError("unverified exclusion target")
    return url


def _finding(response, outcome, target):
    actions = challenge_actions(response)
    if outcome == "challenge_or_ambiguous":
        if actions is None or len(actions) > 1:
            return {"finding": "ambiguous_challenge"}
        if actions:
            return {"finding": actions[0]["type"], "provider": actions[0]["provider"]}
    elif outcome == "http_403" and response.status_code == 403 and actions == []:
        # A CDN name on a 403 does not tell us who refused the request or why.
        return {"finding": "http_403"}
    elif response.status_code == 200 and not response.truncated and actions == []:
        text = response.text
        mime = response.headers.get("content-type", "")
        if outcome == "unrecognized" and (
            response.decoded_text() is None or not _looks_like_robots(text, mime)
        ):
            if re.match(r"\s*<(?:!doctype\s*html|html)\b", text.lstrip("\ufeff"), re.I):
                return {"finding": "html_instead_of_rules"}
            if mime.partition(";")[0].strip().lower() == "application/json":
                return {"finding": "json_instead_of_rules"}
            return {"finding": "unrecognized_rules"}
        if outcome in EXCLUSIONS and _looks_like_robots(text, mime):
            policy = parse_robots(text)
            token = CONFIG.user_agent_token
            if not policy.policy.can_fetch(target, token):
                group = "named" if token.lower() in policy.user_agents else "wildcard"
                return {"finding": f"excluded_{group}", "target": target}
    raise ValueError("outcome differs from recorded response")


def _latest(host, directories):
    if canonical_hostname(host) != host:
        raise ValueError("invalid sample host")
    for directory in reversed(directories):
        path = directory / (host + ".json.gz")
        if path.is_file():
            with gzip.open(path) as stream:
                saved = json.load(stream)
            result = saved.get("result", saved)
            if result["host"] != host:
                raise ValueError("inconsistent capture host")
            return result, saved.get("visits", [saved])
    raise ValueError("missing capture for " + host)


async def review_pages(rows, directories, labels):
    """Compare the observed host's own metadata with the sampled domain's labels."""
    pages = {}
    for row in rows:
        if not row["html"]:
            continue
        host = row["host"]
        _, visits = _latest(host, directories)
        visit = visits[-1]
        observed = visit["host"]
        receipt = visit["requests"][-1]
        url = receipt["url"]
        if (
            host in pages
            or observed != row["last_host"]
            or not url.startswith(f"https://{observed}/")
            or (url != f"https://{host}/" and recovery_url(f"https://{host}/", url) != url)
        ):
            raise ValueError("inconsistent homepage receipt")
        response = await SavedVisit([receipt]).get(url)
        if disposition(response) != "html":
            raise ValueError("not a complete homepage")
        evidence = homepage_evidence(response.text, observed)
        pages[host] = dict(
            observed_host=observed,
            quality=source_quality(response),
            label_check=compare(evidence, labels.get(host)),
        )
    return pages


async def review(rows, directories):
    """Take one terminal receipt per sampled name, with directories oldest first."""
    details = {}
    for row in rows:
        outcome = row["outcome"]
        if outcome not in REVIEW:
            continue
        host = row["host"]
        if host in details:
            raise ValueError("invalid or repeated sample host")
        result, visits = _latest(host, directories)
        visit = visits[-1]
        observed = visit["host"]
        root = f"https://{observed}/"
        rules = root + "robots.txt"
        if (
            observed != row["last_host"]
            or (observed != host and recovery_url(f"https://{host}/", root) != root)
            or visit["requests"][0]["url"] != rules
        ):
            raise ValueError("inconsistent capture host")
        excluded = outcome in EXCLUSIONS
        receipt = visit["requests"][0 if excluded else -1]
        url = receipt["url"]
        step = "rules" if url == rules else "page"
        if step == "page" and url != root and recovery_url(root, url) != url:
            raise ValueError("unexpected page target")
        if (not excluded and step != row["last_step"]) or (excluded and visit["end"] != outcome):
            raise ValueError("inconsistent capture step")
        target = _excluded_url(visits, result, root) if excluded else None
        response = await SavedVisit([receipt]).get(url)
        finding = _finding(response, outcome, target)
        markers = provider_observations([response])
        for key in ("edge_response_hints", "bot_management_hints"):
            hint = markers.get("infrastructure." + key)
            if hint and hint.value:
                finding[key] = hint.value
        details[host] = dict(
            step=step, observed_host=observed, status=response.status_code, **finding
        )
    return details


def summary(details):
    return {
        "total": len(details),
        "by_finding": Counter(r["finding"] for r in details.values()),
        "by_step": {
            step: Counter(r["finding"] for r in details.values() if r["step"] == step)
            for step in ("rules", "page")
        },
        "challenge_providers": Counter(r["provider"] for r in details.values() if "provider" in r),
        "challenge_providers_by_step": {
            step: Counter(
                r["provider"] for r in details.values() if "provider" in r and r["step"] == step
            )
            for step in ("rules", "page")
        },
    }


def compare_gaps(before, after, details):
    """Keep the original missing-site cohorts fixed, including deliberate holds."""
    latest = {row["host"]: row for row in after}
    if len(latest) != len(after) or latest.keys() != {r["host"] for r in before}:
        raise ValueError("different sample or duplicate site")
    if len(before) != len(after):
        raise ValueError("duplicate previous site")
    changes = Counter()
    redirects = Counter()
    for old in before:
        host = old["host"]
        row = latest[host]
        if old["kind"] != row["kind"] or (old["html"] and not row["html"]):
            raise ValueError("changed site type or lost page")
        if old["kind"] != "site" or old["html"]:
            continue
        initial = old["outcome"].partition(":")[0]
        cohort = {
            "redirect": "Redirect",
            "challenge_or_ambiguous": "Challenge",
            "http_403": "Refusal",
            "excluded": "Crawler exclusion",
            "held": "Held offline",
        }.get(initial, "Other")
        evidence = details.get(host, {})
        finding = evidence.get("finding")
        if row["html"]:
            result = "Complete page"
        elif row["outcome"] == "held":
            result = "Held offline"
        elif finding in {"excluded_named", "excluded_wildcard"}:
            result = "Crawler exclusion"
        elif finding in {"challenge", "captcha", "http_403"}:
            result = "Page restriction" if evidence["step"] == "page" else "Rules file restriction"
        elif row["outcome"].startswith("redirect:"):
            result = "Redirect"
        else:
            result = "Inconclusive"
        changes[cohort, result] += 1
        if cohort == "Redirect":
            redirects[row["outcome"].removeprefix("redirect:")] += 1
    return {
        "transitions": [
            {"before": a, "now": b, "count": n} for (a, b), n in sorted(changes.items())
        ],
        "redirect_outcomes": redirects,
    }


def report(counts):
    steps = counts["sites"]["by_step"]
    gaps = Counter()
    for change in counts["transitions"]:
        gaps[change["now"]] += change["count"]
    pages = counts["site_pages"]
    redirects = counts["redirect_outcomes"]
    moved = redirects["different_site"] + redirects["other_subdomain"]
    lines = [
        "# What stopped the visit?",
        "",
        f"Of **{sum(gaps.values())}** missing pages at likely public sites or apps, "
        f"we recovered **{gaps['Complete page']}**. Each site counts once below.",
        "",
        *(f"- {n} — {key}" for key, n in gaps.most_common()),
        "",
        f"Of the **{sum(redirects.values())}** original redirects, **{redirects['html']}** "
        f"now have a complete page. **{moved}** led to a different site "
        f"({redirects['different_site']}) or another subdomain ({redirects['other_subdomain']}). "
        "We did not visit those destinations or assume they blocked access.",
        "",
        "## Where a site challenged or refused our request",
        "",
        "| Request | Challenge or CAPTCHA | Refused (403) without a challenge marker |",
        "| --- | ---: | ---: |",
        *(
            f"| {name} | {steps[k]['challenge'] + steps[k]['captcha']} | {steps[k]['http_403']} |"
            for k, name in (("rules", "Crawler rules"), ("page", "Page"))
        ),
        "",
        "A refusal at the rules file tells us nothing about the page. A plain 403 does not "
        "identify the cause. A crawler exclusion means we read the rules and did not request "
        "the excluded URL.",
        "",
        "Confirmed challenge markers: "
        + ", ".join(
            f"{n} {name.replace('_', ' ')}"
            for name, n in counts["sites"]["challenge_providers"].most_common()
        )
        + ".",
        "",
        "## What the completed pages contained",
        "",
        f"Of **{sum(pages.values())}** complete HTML responses at likely sites, "
        f"**{pages['static_text']}** had at least 50 letters or digits in the page source "
        "outside scripts and other excluded markup. This can include menus and error text; "
        "it does not establish free access.",
        "",
        *(
            f"- {pages[k]} — {name}"
            for k, name in (
                ("script_shell", "Scripts but no detected text"),
                ("client_redirect", "Browser redirect without text"),
                ("bare_acknowledgment", "Plain acknowledgment"),
                ("sparse", "Little or no text"),
                ("unknown", "Inconclusive"),
            )
        ),
        "",
        "[Full sample](outcomes.md) · [Counts and transitions](access.json) · "
        "[Page checks](pages.jsonl) · [Restriction evidence](access.jsonl)",
        "",
    ]
    return "\n".join(lines)


async def main():
    root = Path(__file__).resolve().parents[1] / "data/validation"
    out = root / "wave-1-review"
    out.mkdir(mode=0o700, exist_ok=True)
    dirs = [root / name for name in ("wave-1", "wave-1-redirects", "wave-1-followup")]
    if (out / "outcomes.jsonl").is_file():
        dirs.append(out)
    rows = list(map(json.loads, (dirs[-1] / "outcomes.jsonl").read_text().splitlines()))
    details = await review(rows, dirs)
    sites = {r["host"] for r in rows if r["kind"] == "site"}
    counts = {
        "all": summary(details),
        "sites": summary({h: details[h] for h in sites & details.keys()}),
    }
    if out in dirs:
        before = (dirs[-2] / "outcomes.jsonl").read_text().splitlines()
        counts.update(compare_gaps(list(map(json.loads, before)), rows, details))
        labels = load_labels(root.parents[1] / "validation/wave-1-labels.jsonl")
        pages = await review_pages(rows, dirs, labels)
        counts["site_pages"] = Counter(p["quality"] for h, p in pages.items() if h in sites)
        counts["all_pages"] = Counter(p["quality"] for p in pages.values())
        counts["alternate_label_checks"] = Counter(
            p["label_check"] for h, p in pages.items() if p["observed_host"] != h
        )
        write(
            out / "pages.jsonl",
            "".join(
                json.dumps({"host": h, **p}, sort_keys=True) + "\n"
                for h, p in sorted(pages.items())
            ),
        )
        write(out / "access.md", report(counts))
    write(out / "access.json", json.dumps(counts, sort_keys=True, indent=2) + "\n")
    write(
        out / "access.jsonl",
        "".join(
            json.dumps({"host": h, **r}, sort_keys=True) + "\n" for h, r in sorted(details.items())
        ),
    )


if __name__ == "__main__":
    os.umask(0o077)
    asyncio.run(main())
