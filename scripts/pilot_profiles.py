"""Build the Chrome panel's reference profiles independently of any access measurements."""

import argparse
import csv
import json
import os
import sqlite3
from contextlib import closing

from web_openness.domain_geography import domain_geography
from web_openness.site_catalog import METRICS, digest
from web_openness.study import domain_scores

if __package__:
    from . import crux_pilot, profile_labels, radar_audit
    from .pilot_sources import OUT
    from .wave_report import write
else:
    import crux_pilot
    import profile_labels
    import radar_audit
    from pilot_sources import OUT
    from wave_report import write

CATALOGS = crux_pilot.SAMPLE.parent
TRANCO_SHA = "48b3462149461511f0bbe85d4f7bef12b89051616542224afa4768d9130be5c0"
CORPORA = sorted(METRICS - {"tranco"})


def ranks(path, domains, checksum=TRANCO_SHA):
    """Preserve the published position, including gaps. Never copy a parent's rank to tenants."""
    if digest(path) != checksum:
        raise ValueError("unexpected Tranco list")
    found = {}
    with path.open(encoding="utf-8", newline="") as stream:
        for number, name in csv.reader(stream):
            if name in domains:
                if name in found or int(number) < 1:
                    raise ValueError("invalid Tranco rank")
                found[name] = int(number)
    return found


def corpus_counts(path, domains):
    """Match the study's nonconflicting, domain-level host totals. Missing is never zero."""
    totals = {d: dict.fromkeys(CORPORA) for d in domains}
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        for metric in CORPORA:
            for domain, (_, value) in domain_scores(db, metric).items():
                if domain in totals:
                    totals[domain][metric] = value
        sources = db.execute(
            "SELECT DISTINCT source.id, url, fingerprint FROM source JOIN measure "
            "ON source.id=measure.source WHERE metric != 'tranco' ORDER BY source.id"
        )
        provenance = {s: dict(url=url, sha256=sha) for s, url, sha in sources}
    return totals, provenance


def build(targets, *, folder=CATALOGS, reviewed=profile_labels.REVIEWS, limit=0, keychain=False):
    domains = {t["domain"] for t in targets}
    if len(domains) != len(targets):
        raise ValueError("duplicate panel domain")
    tranco = folder / "PY4VJ.csv"
    db = folder / "research-index.sqlite"
    available = tranco.exists()
    positions = ranks(tranco, domains) if available else {}
    absent = "not_listed" if available else "source_unavailable"
    counts, sources = corpus_counts(db, domains) if db.exists() else ({}, {})
    cache = folder / "radar-crux-202611"
    radar = radar_audit.cached(cache, domains)
    labels = profile_labels.labels_for(targets, radar, catalogs=folder, reviewed=reviewed)
    if limit:
        # Query names, not URLs, labels, rank, review decisions or crawl results.
        missing = [
            t["domain"]
            for t in targets
            if t["review_status"] != "opt_out"
            and not (labels[t["domain"]]["function"] or labels[t["domain"]]["topic"])
        ]
        radar_audit.fill(cache, missing, limit=limit, keychain=keychain)
        radar = radar_audit.cached(cache, domains)
        labels = profile_labels.labels_for(targets, radar, catalogs=folder, reviewed=reviewed)
    rows = []
    for t in targets:
        domain, host = t["domain"], t["host"]
        if t["origin_buckets"].get(host) != t["rank_upper"]:
            raise ValueError("rank belongs to a different origin")
        rows.append(
            dict(
                domain=domain,
                sample=host,
                review=t["review_status"],
                namespace=domain_geography(host),
                crux=dict(
                    month="2026-11",
                    rank_upper=t["rank_upper"],
                    stratum_upper=t["stratum_upper"],
                    probability=t["probability"],
                ),
                tranco_rank=positions.get(domain),
                tranco_status="ranked" if domain in positions else absent,
                radar=radar.get(domain),
                labels=labels[domain],
                corpus=counts.get(domain, dict.fromkeys(CORPORA)),
            )
        )
    return rows, dict(
        tranco={"list": "PY4VJ", "sha256": TRANCO_SHA} if available else None,
        corpus_sources=sources,
        corpus_scope="observed hosts under domain; Dolma 3 sample only",
    )


def save(*, limit=0, keychain=False):
    targets, _ = crux_pilot.plan()
    profiles, manifest = build(targets, limit=limit, keychain=keychain)
    manifest.update(panel_sha256=digest(crux_pilot.SAMPLE), size=len(profiles))
    OUT.mkdir(mode=0o700, parents=True, exist_ok=True)
    write(OUT / "profiles.jsonl", "".join(json.dumps(p, sort_keys=True) + "\n" for p in profiles))
    manifest["profiles_sha256"] = digest(OUT / "profiles.jsonl")
    write(OUT / "profile-sources.json", json.dumps(manifest, indent=2, sort_keys=True) + "\n")
    print(f"{len(profiles)} profiles. Sampled website requests: 0.")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--radar-limit", type=int, default=0, help="optional new gap lookups (1-1000)")
    cli.add_argument("--keychain", action="store_true", help="use the project's macOS Radar entry")
    args = cli.parse_args()
    if not 0 <= args.radar_limit <= 1000 or (args.keychain and not args.radar_limit):
        cli.error("set a positive Radar budget to use the keychain")
    os.umask(0o077)
    save(limit=args.radar_limit, keychain=args.keychain)
