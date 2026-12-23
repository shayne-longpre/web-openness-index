"""Freeze a Chrome-based comparison panel, then check prior captures offline only."""

import hashlib
import json
import lzma
import tarfile
from collections import Counter, defaultdict

from web_openness.domains import registrable_domain
from web_openness.frame import selection_key
from web_openness.governance import CeaseList
from web_openness.site_catalog import digest

if __package__:
    from . import first_wave, site_frame, study, wave_followup
else:
    import first_wave
    import site_frame
    import study
    import wave_followup

CATALOG = first_wave.PLAN.parent
EXPORT = CATALOG / "crux-202611"
OUTPUT = CATALOG / "crux-wave-1-v2.json"
REPORT = first_wave.OUT.parent / "crux-wave-1-coverage-v2.json"
COMMUNITY_SHA = "40ecbabf903b271a9c79eacdcd7573c4cee30c2804beb93268c16430ee549a51"
SEED = "crux-202611-wave-1"
QUOTAS = {1000: 334, 10000: 333, 100000: 333}


def origins(directory):
    """Verify the pinned export before decoding. Match Tranco's 100k cutoff."""
    files = {n: directory / f"{n}.txt.xz" for n in site_frame.CRUX_BANDS}
    checksum = hashlib.sha256()
    for path in files.values():
        checksum.update(path.read_bytes())
    if checksum.hexdigest() != wave_followup.CRUX_CHECKSUM:
        raise ValueError("unexpected Chrome UX export")
    for rank, path in files.items():
        if rank <= max(QUOTAS):
            with lzma.open(path, "rt", encoding="utf-8") as lines:
                for line in lines:
                    yield rank, line.rstrip("\n")


def sample(rows, *, quotas=QUOTAS, seed=SEED):
    """Sample domains within source buckets, without inventing exact ranks or URLs."""
    candidates = defaultdict(dict)
    bands = sorted(quotas)
    for rank, origin in rows:
        if not 0 < rank <= bands[-1] or not origin.startswith("https://"):
            continue
        host = origin.removeprefix("https://")
        try:
            domain = registrable_domain(host)
        except ValueError:
            continue
        if host in {domain, "www." + domain}:
            choices = candidates[domain]
            choices[host] = min(choices.get(host, rank), rank)

    groups = defaultdict(list)
    for domain, choices in candidates.items():
        band = next(n for n in bands if min(choices.values()) <= n)
        groups[band].append(domain)
    targets = []
    for band, quota in quotas.items():
        pool = groups[band]
        if not 0 < quota <= len(pool):
            raise ValueError("insufficient domains in Chrome rank band")
        for domain in sorted(pool, key=lambda d: selection_key(seed, d))[:quota]:
            choices = candidates[domain]
            host = min(choices, key=lambda h: (choices[h], h != domain))
            targets.append(
                dict(
                    domain=domain,
                    host=host,
                    url=f"https://{host}/",
                    rank_upper=choices[host],
                    stratum_upper=band,
                    probability=quota / len(pool),
                    origin_buckets=choices,
                )
            )
    return targets, {k: len(v) for k, v in groups.items()}


def compare(targets, observations):
    """Evidence belongs only to its actual HTTPS host, not its siblings."""
    by_host = defaultdict(list)
    for row in observations:
        by_host[row["host"]].append(row)
    counts = Counter()
    for target in targets:
        rows = by_host[target["host"]]
        rules, html = site_frame.evidence(rows)
        counts.update(
            any_reply=int(any(any(r.get("status", [])) for r in rows)),
            rules=int(rules),
            html=int(html),
            root_html=int(
                any(
                    (r.get("home") or {}).get("result") == "html" and not r.get("landing")
                    for r in rows
                )
            ),
        )
    return counts


def community_holds(path):
    """Read exact domain flags in the pinned category and all of its included lists."""
    if digest(path) != COMMUNITY_SHA:
        raise ValueError("unexpected community archive")
    queue, seen, flagged = ["category-porn"], set(), set()
    with tarfile.open(path) as archive:
        # Index regular files by list name. No filesystem extraction, links or regex evaluation.
        lists = {t.name.rsplit("/", 1)[-1]: t for t in archive if t.isfile() and "/data/" in t.name}
        while queue:
            name = queue.pop()
            if name in seen:
                continue
            if name not in lists:
                raise ValueError("missing community list")
            seen.add(name)
            for raw in archive.extractfile(lists[name]):
                fields = raw.decode().partition("#")[0].split()
                if not fields:
                    continue
                kind, sep, value = fields[0].partition(":")
                if kind == "include" and sep:
                    queue.append(value)
                elif not sep or kind in {"domain", "full"}:
                    flagged.add((value if sep else kind).lower())
    return flagged


def main():
    targets, pools = sample(origins(EXPORT))
    _, held = first_wave.frame()
    wave = json.loads(first_wave.PLAN.read_bytes())
    previous = {r["domain"]: r for r in wave["targets"]}
    cease = CeaseList.load(first_wave.pilot.CEASE)
    directory = CATALOG / "domain-community.tgz"
    flags = community_holds(directory)
    for t in targets:
        prior = previous.get(t["domain"])
        t["tranco_overlap"] = prior is not None
        t["prior_domain_kind"] = (prior or {}).get("review", {}).get("candidate_kind", "unknown")
        if prior and prior["host"] == t["host"] and "review" in prior:
            t["review"] = prior["review"]
        t["hold_sources"] = [
            source
            for source, names in (("first_wave", held), ("community", flags))
            if {t["host"], t["domain"]} & names
        ]
        t["review_status"] = (
            "opt_out"
            if cease.blocks(t["host"])
            else "archive_only"
            if t["hold_sources"]
            else "needs_review"
        )
    plan = dict(
        version=2,
        metric="crux_rank_bucket",
        design="stratified",
        seed=SEED,
        live_approved=False,
        size=len(targets),
        population=pools,
        quotas=QUOTAS,
        targets=targets,
        sources=dict(
            url="https://github.com/crissyfield/crux-dumps/tree/main/2026/11",
            crux_sha256=wave_followup.CRUX_CHECKSUM,
            tranco_plan=digest(first_wave.PLAN),
            community=digest(directory),
            cease_list=digest(first_wave.pilot.CEASE),
        ),
    )
    study.write_json(OUTPUT, plan)
    files = [
        first_wave.OUT / "results.jsonl",
        wave_followup.PREVIOUS,
        wave_followup.OUT / "recovered.jsonl",
    ]
    observations = (
        obs
        for path in files
        for row in map(json.loads, path.read_text().splitlines())
        for obs in row.get("observations", [row])
    )
    report = dict(
        sample_sha256=digest(OUTPUT),
        captures={path.parent.name: digest(path) for path in files},
        domains=len(targets),
        population=pools,
        overlap=sum(t["tranco_overlap"] for t in targets),
        exact_host_overlap=sum(
            t["host"] == previous.get(t["domain"], {}).get("host") for t in targets
        ),
        exact_reviewed_pairs=sum("reviewed_topic" in t.get("review", {}) for t in targets),
        two_origins=sum(len(t["origin_buckets"]) == 2 for t in targets),
        review=Counter(t["review_status"] for t in targets),
        prior_domain_kind=Counter(t["prior_domain_kind"] for t in targets),
        observed_at_exact_host=compare(targets, observations),
    )
    study.write_json(REPORT, report)
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
