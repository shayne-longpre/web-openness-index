"""Build the offline Access Atlas from public validation records only."""

import argparse
import json
from collections import defaultdict
from pathlib import Path
from urllib.parse import quote, urlsplit

from atlas_sections import FIRST_RELEASE, IMPORTANCE, QUESTIONS, SECTIONS, field_placements

ROOT = Path(__file__).resolve().parents[1]
VALIDATION = ROOT / "validation"
REPOSITORY = "https://github.com/shayne-longpre/web-openness-index"
GITHUB = REPOSITORY + "/blob/"
LATEST_POLICY = "policy-release"
# Immutable evidence links survive deletion of the working branch.
EDITION = "760eaffda8e6a50aa6e8e4bb887109cbfed78257"
PRIORITIES = (
    "crawler.bot_categories",
    "human.login_required",
    "legal.license",
    "agent.openapi",
    "crawler.browser_http_difference",
    "legal.ai_restrictions",
    "legal.scraping_restrictions",
    "infrastructure.challenge_response",
    "human.paywall_detected",
    "economic.subscription_required",
)


def read(path: Path):
    return json.loads(path.read_text())


def apply_policy_audit(report, audit):
    """Update the display copy only; the historical scorecard keeps the frozen result."""
    if report.get("cohort") != audit["cohort"]:
        return
    correction = audit["disputed"]
    (case,) = [c for c in report["cases"] if c["id"] == correction["id"]]
    observation = case["fields"][correction["field"]]
    assert observation["expected"] == correction["original_meaning"]
    observation.update(
        expected=correction["audited_meaning"],
        span_supported_match=False,
        result="restriction_missed_in_both_first_label_and_scan",
        audit_file="policy-transfer-reserve-audit.json",
    )


def short_value(value):
    if value is None:
        return ""
    if isinstance(value, dict) and value and all(isinstance(v, bool) for v in value.values()):
        return f"{sum(value.values())} true, {len(value) - sum(value.values())} false"
    text = json.dumps(value, ensure_ascii=False) if not isinstance(value, str) else value
    return text if len(text) <= 180 else text[:177] + "…"


def atlas(revision: str):
    base = GITHUB + quote(revision, safe="/") + "/validation/"
    guide = read(ROOT / "docs/signal-guide.json")
    urls = {r["id"]: r["url"] for p in sorted(VALIDATION.glob("targets*.json")) for r in read(p)}
    samples = defaultdict(list)
    audit = read(VALIDATION / "policy-transfer-reserve-audit.json")
    for path in sorted(VALIDATION.glob("results-*.json")):
        # Keep corrected runs for display; earlier versions remain in the repository.
        if any(x in path.stem for x in ("-before", "-initial", "-unfixed")) or path.stem.endswith(
            (
                "11-28-original",
                "11-28-providers",
                "11-29-paid-notices",
                "work-subscription-replay",
                "11-30-article-paragraphs",
                "11-30-publisher",
                "11-29-publisher-policy",
                "11-30-policy-development",
            )
        ):
            continue
        report = read(path)
        if report.get("mode") == "original_html_archive_replay":
            samples["economic.subscription_required"].append(
                {
                    "case": "Archived media catalog",
                    "outcome": report["outcome"],
                    "value": short_value(report["value"]),
                    "report": base + path.name,
                    "mode": report["mode"],
                    "evidence": "Original archived HTML; no live visit.",
                    "result": "match" if report["matched"] else "mismatch",
                    "path": "",
                }
            )
        if report.get("mode") in {
            "offline_complete_archive_text_through_linked_policy_probe",
            "offline_archive_policy_reader_trial",
        }:
            apply_policy_audit(report, audit)
            for case in report["cases"]:
                if path.stem.endswith(("-policy-repair", "-repair-v2", "-development")):
                    split = "Previously seen"
                elif case["split"] in {
                    "holdout",
                    "reserve",
                    "final",
                    "transfer-primary",
                    "transfer-reserve",
                    "december-transfer",
                    "december-list",
                    "permission-first",
                    "release",
                }:
                    split = "Previously unseen"
                else:
                    split = "Development"
                for action, comparison in case["fields"].items():
                    verdict = comparison["span_supported_match"]
                    note = (
                        "The document matched, but not on the labeled passage."
                        if comparison["result"] == "document_positive_only"
                        else comparison["result"].replace("_", " ").capitalize() + "."
                    )
                    samples[f"legal.{action}_restrictions"].append(
                        {
                            "case": case["id"],
                            "outcome": comparison["outcome"],
                            "value": ", ".join(r["id"] for r in comparison["rules"]),
                            "report": base + comparison.get("audit_file", path.name),
                            "mode": report["mode"],
                            "evidence": f"{split} archive text. {note}",
                            "result": {True: "match", False: "mismatch", None: "not comparable"}[
                                verdict
                            ],
                            "path": "",
                        }
                    )
        for r in report.get("results", []):
            samples[r["signal"]].append(
                {
                    "case": r["case"],
                    "outcome": r["actual_outcome"],
                    "value": "Unknown"
                    if r["actual_outcome"] == "observed"
                    and r["value_path"]
                    and r["actual_value"] is None
                    else short_value(r["actual_value"]),
                    "evidence": r["evidence"],
                    "mode": report.get("mode"),
                    "report": base + path.name,
                    "result": r["result"],
                    "path": ".".join(map(str, r["value_path"])),
                }
            )
        if report.get("mode") == "offline_text_only_two_mock_gets_per_input":
            panel = "Development replay" if "development" in path.stem else "Held-out comparison"
            for case in report["cases"]:
                for action, comparison in case["results"].items():
                    samples[f"legal.{action}_restrictions"].append(
                        {
                            "case": case["id"],
                            "outcome": comparison["outcome"],
                            "value": ", ".join(comparison["rules"]),
                            "report": base + path.name,
                            "evidence": f"{panel} on published text. Expected: "
                            + comparison["label"].replace("_", " ")
                            + ". This is not a live fetch.",
                            "result": {True: "match", False: "mismatch", None: "not comparable"}[
                                comparison["match"]
                            ],
                            "path": "",
                        }
                    )
    for row in read(VALIDATION / "reuse-panel.json"):
        value = row["expected"]
        samples["crawler.reuse_declarations"].append(
            {
                "case": row["host"],
                "outcome": "observed" if value else ("no_evidence" if value == {} else "skipped"),
                "value": short_value(value),
                "report": base + "reuse-panel.json",
                "mode": "offline_http_replay",
                "result": "match",
                "path": "",
                "evidence": "Supported clues on the recorded responses only. No rights inferred.",
            }
        )
    benchmark = read(VALIDATION / "reader-benchmark.json")
    for source, _, prose, free, notice in benchmark["labels"]:
        review = benchmark["review"].get(source)
        values = {"prose": prose, "free_declaration": free, "notice": notice}
        if review:
            values[review["field"]] = review["observed"]
        samples["human.article_evidence"].append(
            {
                "case": source,
                "outcome": "error" if prose == "unavailable" else "observed",
                "value": short_value(values),
                "report": base + "reader-benchmark.json",
                "mode": "offline_http_replay",
                "path": "",
                "result": "mismatch" if review else "match",
                "evidence": review["reason"] if review else "Static HTML only. Not reading access.",
            }
        )
    gateways = read(VALIDATION / "gateway-transfer.json")["cases"]
    for case in gateways:
        scan = case["scan"]
        basis = (scan["value"] or {}).get("basis")
        if scan["outcome"] not in {"observed", "no_evidence"} or basis != case["expected_basis"]:
            raise ValueError(f"Review gateway comparison: {case['domain']}")
        samples["agent.tollbit_gateway"].append(
            {
                "case": case["domain"],
                "outcome": scan["outcome"],
                "value": basis or "",
                "evidence": "Compared with a separate DNS lookup. No gateway request.",
                "mode": "dns_comparison",
                "report": base + "gateway-transfer.json",
                "result": "match",
                "path": "basis",
            }
        )
    examples = read(VALIDATION / "atlas-homepages.json")
    original_fields = guide["fields"].keys() - {
        "crawler.purpose_policies",
        "crawler.content_signals",
        "crawler.page_directives",
        "human.article_evidence",
        "agent.access_declarations",
        "agent.api_operations",
        "crawler.reuse_declarations",
    }
    if any(case["fields"].keys() != original_fields for case in examples):
        raise ValueError("historical examples must cover the original registry exactly")
    placements = field_placements(guide["fields"])
    fields = []
    for line in (ROOT / "docs/signals.md").read_text().splitlines():
        if not line.startswith("| `"):
            continue
        key, group, what, how, _code, live, status = [s.strip() for s in line[1:-1].split("|")]
        key = key.strip("`")
        fields.append(
            dict(
                key=key,
                **guide["fields"][key],
                **placements[key],
                first_release=key in FIRST_RELEASE,
                group=group,
                what=what,
                how=how,
                status=status,
                live=live == "Y",
                samples=samples[key],
                readings=[
                    {
                        "site": case["site"],
                        "outcome": case["fields"].get(key, ["not_recorded"])[0],
                        "value": case["fields"].get(key, [None, None])[1],
                    }
                    for case in examples
                ],
            )
        )
    if {f["key"] for f in fields} != set(guide["fields"]) or len(fields) != len(guide["fields"]):
        raise ValueError("registry and field guide disagree")
    order = {key: i for i, key in enumerate(placements)}
    fields.sort(key=lambda f: order[f["key"]])

    def results(stem):
        return read(VALIDATION / f"results-2026-11-29-{stem}.json")["results"]

    neutral = {
        r["case"]: r["actual_value"]
        for r in results("rules")
        if r["signal"] == "crawler.homepage_policy_allowed"
    }
    rule_sources = read(VALIDATION / "labels-2026-11-29-ai-root.json")["sources"]
    bots = [
        dict(
            site=urlsplit(rule_sources[r["case"]]["requested_url"]).hostname.removeprefix("www."),
            case=r["case"],
            values=r["actual_value"],
            neutral=neutral.get(r["case"]),
        )
        for r in results("ai-root")
    ]

    def cards(rows, titles, filename):
        return [
            dict(
                case=r["case"],
                title=titles[r["case"]],
                description=r["evidence"],
                positive=r["actual_outcome"] == "observed",
                url=base + filename,
            )
            for r in rows
        ]

    apis = cards(
        results("specs"),
        {
            "ask-earth": "Ask the Earth",
            "vike": "Vike",
            "domain-data": "Open Domain Data",
            "flow-data": "FlowData",
        },
        "results-2026-11-29-specs.json",
    )
    providers = cards(
        [
            r
            for r in results("challenge-pair")
            if r["signal"] == "infrastructure.challenge_response"
        ],
        {"course-index": "Ordinary response", "course-challenge": "Challenge response"},
        "results-2026-11-29-challenge-pair.json",
    )
    pilot = read(VALIDATION / "results-2026-11-30-purchase-repair.json")["results"]
    receipts = {r["case"]: r for r in read(VALIDATION / "publisher-receipts.json")}
    people = []
    for key, title, tier, reading in (
        (
            "letterharbor-free",
            "Newsletter launch checklist",
            "Open",
            "The full checklist is public. Paid links below it lead to other works.",
        ),
        (
            "letterharbor-member",
            "Writing a welcome email",
            "Free account",
            "The introduction is public. The rest requires free membership.",
        ),
        (
            "letterharbor-paid",
            "Sponsorship rate card",
            "Paid membership",
            "The introduction is public. A notice reserves the template for paying subscribers.",
        ),
    ):
        comparisons = [
            r for r in pilot if r["case"] == key and r["signal"] == "human.paywall_detected"
        ]
        (row,) = comparisons
        receipt = receipts[key]
        if not receipt["complete"] or receipt["status"] != 200:
            raise ValueError("lead no longer supported by pilot receipts")
        measurement = "Paid notice found." if row["actual_value"] else "No paid marker found."
        if key == "letterharbor-member" and any(
            r["case"] == key
            and r["signal"] == "economic.registration_required"
            and r["actual_value"] is True
            for r in pilot
        ):
            measurement += " Free registration notice found."
        people.append(
            dict(
                case=key,
                title=title,
                tier=tier,
                reading=reading,
                measurement=measurement,
                source=urls["letterharbor-index"],
                url=receipt["url"],
            )
        )
    return dict(
        access=guide["access_types"],
        sections=SECTIONS,
        importance=IMPORTANCE,
        fields=fields,
        questions=QUESTIONS,
        pilot=read(VALIDATION / "atlas-pilot.json"),
        panel=read(VALIDATION / "access-panel.json"),
        pages=read(VALIDATION / "page-pairs.json")["pages"],
        ranked=read(VALIDATION / "ranked-rules-pilot.json")["rows"],
        gateways=[{"domain": c["domain"], "basis": c["expected_basis"]} for c in gateways],
        docs_url=REPOSITORY + "/tree/" + quote(revision, safe="/") + "/docs/",
        tests_url=REPOSITORY + "/tree/" + quote(revision, safe="/") + "/tests/",
        bots=bots,
        apis=apis,
        providers=providers,
        people=people,
        offers=read(VALIDATION / "publisher-offers.json"),
        examples_url=base + "atlas-homepages.json",
    )


def policy_scorecard():
    """Each denominator is comparable documents, not clauses or sites crawled."""
    rows = []
    for label, name, split in (
        ("Original reader", "2026-11-30-full-policy-panel", "holdout"),
        ("After repair 1", "2026-12-01-fresh-policy-panel", "holdout"),
        ("After repair 2", "2026-12-01-reserve-policy-panel", "reserve"),
        ("After repair 3", "2026-12-01-final-policy-panel", "final"),
        ("After repair 4", "2026-12-01-policy-transfer-primary", "transfer-primary"),
        (
            "After repair 5 (frozen labels)",
            "2026-12-01-policy-transfer-reserve",
            "transfer-reserve",
        ),
        ("After repair 6 (same reader)", "2026-12-01-december-transfer", "december-transfer"),
        ("After repair 7 (separate reader)", "december-list-holdout", "december-list"),
        ("After repair 8 (permission-first)", "permission-first-holdout", "permission-first"),
        ("Release test (live scraping reader; experimental AI reader)", LATEST_POLICY, "release"),
    ):
        filename = f"results-{name}.json"
        scores = read(VALIDATION / filename)["summary"][split]
        cells = "".join(
            f"<td>{scores[key]['span_supported_matches']} / {scores[key]['scored']}</td>"
            for key in ("scraping", "ai")
        )
        rows.append(
            f'<tr><th scope="row"><a href="<!-- EVIDENCE_ROOT -->/validation/{filename}">'
            f"{label}</a></th>{cells}</tr>"
        )
    return "".join(rows)


def policy_finding(cases, field):
    decisions = [c["fields"][field] for c in cases]
    positives = [d for d in decisions if d["expected"] in {"restriction", "qualified"}]
    negatives = [
        d
        for d in decisions
        if d["expected"] in {"no_explicit", "different_actor", "explicit_grant"}
    ]
    hits = sum(d["span_supported_match"] is True for d in positives)
    abstentions = sum(d["span_supported_match"] is True for d in negatives)
    return (
        f"Against the first reader's labels, {hits} of {len(positives)} restrictions matched, "
        "including whether a condition applied. The reader correctly found no restriction "
        f"in {abstentions} of {len(negatives)} comparable controls."
    )


def render(revision: str):
    edition = atlas(revision)
    status = {f["key"]: f["status"] for f in edition["fields"]}
    priority_ready = sum(status[key] == "Ready" for key in PRIORITIES)
    data = json.dumps(edition, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")
    source = (ROOT / "scripts/atlas_template.html").read_text()
    latest = read(VALIDATION / f"results-{LATEST_POLICY}.json")
    apply_policy_audit(latest, read(VALIDATION / "policy-transfer-reserve-audit.json"))
    cases = latest["cases"]
    return (
        source.replace("<!-- POLICY_SCORECARD -->", policy_scorecard())
        .replace(
            "<!-- ATLAS_CSS -->",
            (ROOT / "scripts/atlas.css").read_text()
            + (ROOT / "scripts/atlas_pilot.css").read_text(),
        )
        .replace("<!-- SCRAPING_FINDING -->", policy_finding(cases, "scraping"))
        .replace("<!-- AI_FINDING -->", policy_finding(cases, "ai"))
        .replace("<!-- EVIDENCE_ROOT -->", GITHUB + quote(revision, safe="/"))
        .replace("<!-- PRIORITY_COUNT -->", f"{priority_ready} of {len(PRIORITIES)}")
        .replace(
            "<!-- ATLAS_DATA -->",
            f'<script type="application/json" id="atlas-data">{data}</script>',
        )
        .replace(
            "<!-- ATLAS_JS -->",
            "<script>"
            + (ROOT / "scripts/atlas.js")
            .read_text()
            .replace("/* PILOT_VIEW */", (ROOT / "scripts/atlas_pilot.js").read_text())
            + "</script>",
        )
    )


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument(
        "--revision", default=EDITION, help="GitHub commit containing this edition's evidence"
    )
    cli.add_argument("--output", default=ROOT / "docs/access-atlas.html", type=Path)
    cli.add_argument("--check", action="store_true", help="fail if the checked-in HTML is stale")
    args = cli.parse_args()
    html = render(args.revision)
    if args.check:
        if not args.output.exists() or args.output.read_text() != html:
            cli.exit(1, "Atlas is stale: run python3 scripts/build_atlas.py\n")
    else:
        args.output.write_text(html)
