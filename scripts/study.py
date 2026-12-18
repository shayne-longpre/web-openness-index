"""Build frozen domain samples or reweight existing measurements. No network access."""

import argparse
import json
import sqlite3
import tarfile
from collections import Counter, defaultdict
from contextlib import closing
from dataclasses import asdict
from pathlib import Path

from web_openness.domain_labels import load_labels
from web_openness.domains import canonical_hostname
from web_openness.models import DomainSnapshot
from web_openness.probes.access_rules import PANEL
from web_openness.site_catalog import METRICS, digest
from web_openness.site_profile import catalog_labels
from web_openness.study import domain_of, domain_scores, draw, exposure, summarize

DEFAULT_DB = Path("data/catalogs/research-index.sqlite")
WEIGHTS = ["equal", "tranco", "c4_tokens", "rf_tokens", "dolma_tokens", "dolma3_bytes"]
REVIEW_FACETS = ["reviewed_function", "reviewed_topic", "candidate_kind", "label_status"]
FACETS = [
    *REVIEW_FACETS,
    "domain_topic",
    "function",
    "topic",
    "user_content",
    "format",
    "schema_hint",
    "language",
]


CURLIE_SHA = "04d74326514579ecbc35c12c9bae33b90937fa9b856a15cfa18450dbd68406b2"
CATEGORIES = [
    "arts",
    "business",
    "computers",
    "games",
    "health",
    "home",
    "kids_and_teens",
    "news",
    "recreation",
    "reference",
    "science",
    "shopping",
    "society",
    "sports",
]


def domain_topics(path, domains):
    """Use the frozen apex labels as historical context, never as exact-host annotations."""
    if not path:
        return {}
    if digest(path) != CURLIE_SHA:
        raise ValueError("expected the Curlie benchmark v1 from Zenodo 19943663")
    topics = {}
    with tarfile.open(path, "r:gz") as archive:
        for member in ("train.jsonl", "val.jsonl", "test.jsonl"):
            with archive.extractfile(member) as lines:
                for line in lines:
                    row = json.loads(line)
                    domain = row["text"]
                    if domain.isascii() and domain not in domains:
                        continue
                    domain = canonical_hostname(domain)
                    if domain in domains:
                        topics[domain] = [
                            c
                            for c, flag in zip(CATEGORIES, row["class_vector"], strict=True)
                            if flag
                        ]
    return topics


def unique(items):
    result = dict(items)
    if len(result) != len(items):
        raise ValueError("duplicate key")
    return result


def visits(path):
    if not path:
        return {}
    raw = json.loads(path.read_bytes(), object_pairs_hook=unique)
    if not raw["source"].strip() or not raw["period"].strip():
        raise ValueError("visits require a source and period")
    scores = {}
    for domain, value in raw["domains"].items():
        if domain_of(domain) != domain or type(value) is not int or value < 0:
            raise ValueError("expected canonical domain and nonnegative integer visits")
        scores[domain] = (domain, value)
    return scores


def write_json(path, data):
    path.parent.mkdir(exist_ok=True, parents=True)
    with path.open("x", encoding="utf-8") as out:
        json.dump(data, out, ensure_ascii=False, allow_nan=False, sort_keys=True)
        out.write("\n")


def plan(db, args, sources):
    scores = visits(args.visits) if args.metric == "visits" else domain_scores(db, args.metric)
    # Recorded zeros remain known exposures in reports, not positive corpus contributors.
    scores = {d: pair for d, pair in scores.items() if pair[1] > 0}
    targets = draw(scores, metric=args.metric, design=args.design, seed=args.seed, size=args.size)
    labels = catalog_labels(db)
    review = load_labels(args.labels) if args.labels else {}
    topics = domain_topics(args.curlie, {t.domain for t in targets})
    summary = dict(
        version=1,
        domain_topics=len(topics),
        metric=args.metric,
        design=args.design,
        seed=args.seed,
        size=args.size,
        frame_size=len(scores),
        sources=sources,
        strata=Counter(t.stratum for t in targets),
    )
    if args.labels:
        summary["label_status"] = Counter(
            review[t.host].status if t.host in review else "unknown" for t in targets
        )
    write_json(
        args.output,
        {
            **summary,
            "targets": [
                {
                    **asdict(t),
                    "domain_topic": topics.get(t.domain, []),
                    "labels": labels.get(t.host, {}),
                    **({"review": review[t.host].facets()} if t.host in review else {}),
                }
                for t in targets
            ],
        },
    )
    print(json.dumps(summary, indent=2))


def read_results(path, purpose, *, pages=False):
    """One root per domain and wave. Accept pilot JSONL or a fresh snapshot directory."""
    results = {}
    if path.is_dir():
        records = (json.loads(f.read_bytes()) for f in path.rglob("*.json"))
    else:
        records = (json.loads(line) for line in path.read_text().splitlines())
    for row in records:
        if "observations" in row:
            snap = DomainSnapshot.model_validate(row)
            if not snap.target_url or not snap.target_url.startswith(f"https://{snap.domain}/"):
                raise ValueError("expected an exact HTTPS target")
            if not pages and snap.target_url != "https://" + snap.domain + "/":
                raise ValueError("use only HTTPS homepage snapshots from one wave")
            host, key = snap.domain, snap.target_url if pages else snap.domain
            profile = {"run_id": snap.run_id}
            finding = snap.observations.get("crawler.purpose_policies")
            group = finding.value[purpose] if finding and finding.outcome == "observed" else None
            if group and sorted(group["allowed"] + group["disallowed"]) != sorted(PANEL[purpose]):
                raise ValueError("different bot panel")
            denied = group["disallowed"] if group else None
        else:
            if pages:
                raise ValueError("expected page snapshots, not roots")
            host = key = row["host"]
            profile = row.get("home", {}).get("profile") or {}
            denied = row.get("root_excludes")
        if canonical_hostname(host) != host or key in results:
            raise ValueError("expected one record per canonical host")
        if denied is not None and not isinstance(denied, list):
            raise ValueError("expected denied names or null")
        if denied and not set(denied).issubset(set().union(*PANEL.values())):
            raise ValueError("unknown crawler name in root exclusions")
        outcome = None if denied is None else bool(set(denied).intersection(PANEL[purpose]))
        results[key] = (outcome, profile)
    if not results:
        raise ValueError("no results")
    return results


def report(db, args, sources):
    results = read_results(args.results, args.purpose)
    if args.profiles:
        if not args.profiles.is_dir():
            raise ValueError("expected a directory of study profiles")
        for path in args.profiles.glob("*.jsonl"):
            profile = json.loads(path.read_bytes())
            host = profile["host"]
            if host not in results or profile["url"] != "https://" + host + "/":
                raise ValueError("profiles must match the observed homepages")
            if profile["run_id"] != results[host][1].get("run_id"):
                raise ValueError("profile belongs to another scan")
            results[host] = (results[host][0], profile["profile"] or {})
    design = "descriptive"
    if args.plan:
        frame = json.loads(args.plan.read_bytes())
        if frame["sources"]["catalog"] != sources["catalog"] or frame["version"] != 1:
            raise ValueError("use the frozen catalog and plan version")
        if args.labels and frame["sources"].get("labels", sources["labels"]) != sources["labels"]:
            raise ValueError("labels differ from the frozen plan")
        sources["plan"] = digest(args.plan)
        sources["selection"] = frame["sources"]
        targets = frame["targets"]
        if len(targets) != frame["size"] or results.keys() - {t["host"] for t in targets}:
            raise ValueError("results do not match this plan")
        design = frame["design"]
    else:
        targets = [{"host": h, "domain": domain_of(h), "probability": 1} for h in results]
    if len({t["domain"] for t in targets}) != len(targets):
        raise ValueError("multiple hosts in one domain; choose one per wave")
    labels = catalog_labels(db)
    review = load_labels(args.labels) if args.labels else {}
    if args.by in REVIEW_FACETS and not review and not any(t.get("review") for t in targets):
        raise ValueError("provide --labels or an annotated plan")
    topics = (
        domain_topics(args.curlie, {t["domain"] for t in targets})
        if args.by == "domain_topic"
        else {}
    )
    groups = defaultdict(list)
    for t in targets:
        host, domain = t["host"], t["domain"]
        if domain_of(host) != domain:
            raise ValueError("domain mismatch")
        value, profile = results.get(host, (None, {}))
        tags = labels.get(host, {}).get(args.by) or profile.get(args.by)
        if args.by in REVIEW_FACETS:
            current = t.get("review", {})
            if args.labels:
                current = review[host].facets() if host in review else {}
            tags = current.get(args.by)
            if args.reference_only and current.get("label_status") not in {
                "reference",
                "reference_and_agreement",
            }:
                tags = None
        if args.by == "domain_topic":
            tags = t.get("domain_topic") or topics.get(domain)
        if isinstance(tags, str):
            tags = [tags.lower()] if args.by == "language" else [tags]
        for name in (tags or ["unknown"]) if args.by else ["all"]:
            groups[name].append((domain, value, t["probability"]))
    table = defaultdict(dict)
    weights = {}
    for metric in args.weights:
        if metric == "equal":
            continue
        scores = visits(args.visits) if metric == "visits" else domain_scores(db, metric)
        weights[metric] = {d: v for d, (_, v) in scores.items()}
    for metric in args.weights:
        values = weights.get(metric, {})
        for name, units in groups.items():
            table[name][metric] = summarize(
                (v, exposure(metric, values.get(d)), p)
                for d, v, p in units
                if not args.common or all(w.get(d, 0) > 0 for w in weights.values())
            )
    output = dict(
        common_positive=args.common,
        design=design,
        sources=sources,
        group_by=args.by,
        measure="root_excludes_any",
        purpose=args.purpose,
        bots=PANEL[args.purpose],
        groups=table,
    )
    if args.by in REVIEW_FACETS:
        output["reference_only"] = args.reference_only
    if args.output:
        write_json(args.output, output)
    else:
        print(json.dumps(output, indent=2, sort_keys=True))


def page_report(args):
    """Match page mass only to the requested URL, never to siblings or the root."""
    results = read_results(args.results, args.purpose, pages=True)
    frame = json.loads(args.pages.read_bytes())
    metric = frame["metric"]
    if metric not in {"measured_pageviews", "observed_text_bytes"}:
        raise ValueError("expected measured views or observed bytes")
    design = frame["selection"]
    if design not in {"uniform", "descriptive_top"}:
        raise ValueError("unknown page selection")
    hosts = {t["host"] for t in frame["targets"]}
    if len(hosts) != len(frame["targets"]):
        raise ValueError("duplicate host in page frame")
    probabilities = dict.fromkeys(hosts, 1.0)
    if args.plan:
        if design != "uniform":
            raise ValueError("top pages describe their slice only; omit --plan")
        selected = json.loads(args.plan.read_bytes())["targets"]
        probabilities = {t["host"]: t["probability"] for t in selected}
        if hosts != probabilities.keys() or len(hosts) != len(selected):
            raise ValueError("domain and page frames disagree")
    rows = {}
    for group in frame["targets"]:
        host = group["host"]
        pages = group["pages"]
        eligible = group["eligible"]
        if len(pages) != min(frame["limit"], eligible):
            raise ValueError("missing selected pages")
        if not pages:
            continue
        p = len(pages) / eligible if design == "uniform" else 1.0
        if design == "uniform" and group["page_probability"] != p:
            raise ValueError("inconsistent page probability")
        for page in pages:
            url = page["url"]
            if not url.startswith(f"https://{host}/") or url in rows:
                raise ValueError("unexpected or repeated page URL")
            value, _ = results.get(url, (None, {}))
            rows[url] = (value, page[metric], probabilities[host] * p)
    if results.keys() - rows.keys():
        raise ValueError("unplanned page measurement")
    return {
        "purpose": args.purpose,
        "measure": "page_excludes_any",
        "bots": PANEL[args.purpose],
        "selection": design,
        "pages_sha256": digest(args.pages),
        "plan_sha256": digest(args.plan) if args.plan else None,
        "hosts_without_pages": sum(not t["pages"] for t in frame["targets"]),
        "equal_page": summarize((v, 1, p) for v, _, p in rows.values()),
        metric: summarize(rows.values()),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--labels", type=Path, help="reviewed exact-host labels JSONL")
    parser.add_argument("--curlie", type=Path, help="optional Curlie v1 domain-topic archive")
    parser.add_argument("--db", type=Path, default=DEFAULT_DB)
    parser.add_argument("--visits", type=Path, help="local measured domain visits with provenance")
    commands = parser.add_subparsers(required=True)
    make = commands.add_parser("plan")
    make.add_argument("output", type=Path)
    make.add_argument("--size", type=int, required=True)
    make.add_argument("--design", choices=("stratified", "top"), default="stratified")
    make.add_argument("--metric", choices=sorted(METRICS | {"visits"}), default="tranco")
    make.add_argument("--seed", required=True)
    make.set_defaults(run=plan)
    show = commands.add_parser("report")
    show.add_argument("results", type=Path)
    show.add_argument("--plan", type=Path, help="include missing measurements as unknown")
    show.add_argument("--profiles", type=Path)
    show.add_argument("--purpose", choices=PANEL, default="ai_training")
    show.add_argument(
        "--common", action="store_true", help="require positive exposure for all weights"
    )
    show.add_argument("--by", choices=FACETS)
    show.add_argument(
        "--reference-only",
        action="store_true",
        help="group directory-only matches under unknown for reviewed function or topic",
    )
    show.add_argument(
        "--weights", nargs="+", choices=sorted(METRICS | {"equal", "visits"}), default=WEIGHTS
    )
    show.add_argument("--output", type=Path)
    show.set_defaults(run=report)
    pages = commands.add_parser("page-report")
    pages.add_argument("results", type=Path)
    pages.add_argument("pages", type=Path, help="corpus_pages.py output")
    pages.add_argument("--plan", type=Path, help="domain plan used for the page frame")
    pages.add_argument("--purpose", choices=PANEL, default="ai_training")
    pages.set_defaults(run=page_report)
    args = parser.parse_args()
    if (
        args.run is report
        and args.reference_only
        and args.by not in {"reviewed_function", "reviewed_topic"}
    ):
        parser.error("--reference-only needs --by reviewed_function or reviewed_topic")
    if args.run is page_report:
        print(json.dumps(page_report(args), indent=2, sort_keys=True))
        return
    if not args.visits and "visits" in getattr(args, "weights", [getattr(args, "metric", None)]):
        parser.error("provide --visits before the subcommand")
    sources = {"catalog": digest(args.db)}
    if args.labels:
        sources["labels"] = digest(args.labels)
    if args.curlie:
        sources["domain_topics"] = CURLIE_SHA
    if args.visits:
        sources["visits"] = digest(args.visits)
    with closing(sqlite3.connect(args.db.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        args.run(db, args, sources)


if __name__ == "__main__":
    main()
