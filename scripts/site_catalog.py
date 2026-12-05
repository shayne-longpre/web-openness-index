"""Build, query or explain an offline catalog. Never contacts the websites."""

import argparse
import csv
import json
import os
import sqlite3
import sys
import tempfile
from contextlib import closing
from pathlib import Path
from urllib.parse import urlsplit

import httpx
from publisher_offers import REFERENCES, lookup

from web_openness.catalogs import ReferenceClient
from web_openness.domains import canonical_hostname
from web_openness.schema import load_domain_snapshot_json
from web_openness.signals import SIGNAL_KEYS
from web_openness.site_catalog import (
    DPI_BASE,
    DPI_INPUTS,
    METRICS,
    estimate_docs,
    popularity_of_labeled_hosts,
    populate,
    ranked,
)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", required=True, type=Path)
    commands = parser.add_subparsers(dest="action", required=True)
    commands.add_parser(
        "init", help="download pinned Tranco/DPI references and use bundled domain totals"
    )
    build = commands.add_parser("build")
    build.add_argument("--tranco", type=Path, required=True, help="refresh_catalogs frame manifest")
    build.add_argument("--counts", type=Path, required=True)
    build.add_argument("--labels", type=Path, required=True)
    build.add_argument("--modern", type=Path, required=True, help="dolma3_sample output directory")
    rank = commands.add_parser("rank")
    rank.add_argument("--by", choices=sorted(METRICS), required=True)
    rank.add_argument("--limit", type=int, default=100)
    rank.add_argument("--parent", action="store_true")
    rank.add_argument("--label", nargs=2, metavar=("FACET", "VALUE"))
    cohort = commands.add_parser(
        "cohort", help="rank labeled hosts by their host or parent popularity"
    )
    cohort.add_argument("--label", nargs=2, required=True, metavar=("FACET", "VALUE"))
    cohort.add_argument("--limit", type=int, default=100)
    explain = commands.add_parser("explain")
    explain.add_argument("host")
    join = commands.add_parser(
        "join", help="join saved page observations to exact-host evidence; JSON lines"
    )
    join.add_argument("snapshots", nargs="+", type=Path)
    join.add_argument("--signal", required=True, action="append", choices=sorted(SIGNAL_KEYS))
    join.add_argument("--publisher-offers", action="store_true", help="add dated reference context")
    estimate = commands.add_parser(
        "estimate", help="Dolma 3 web-component document total and sampling error"
    )
    estimate.add_argument("host")
    args = parser.parse_args()
    if args.action in {"build", "init"}:
        if args.db.exists():
            parser.error("choose a new database path")
        args.db.parent.mkdir(parents=True, exist_ok=True)
        root = Path(__file__).resolve().parents[1] / "validation"
        with tempfile.TemporaryDirectory(dir=args.db.parent) as tmp:
            stage = Path(tmp) / "catalog.db"
            if args.action == "init":
                with httpx.Client(timeout=45) as client:
                    frame = ReferenceClient(client).tranco("PY4VJ", limit=100_000)
                    if (
                        frame["download_sha256"]
                        != "48b3462149461511f0bbe85d4f7bef12b89051616542224afa4768d9130be5c0"
                    ):
                        raise ValueError("pinned Tranco file changed")
                    args.tranco = Path(tmp) / "tranco.json"
                    args.tranco.write_text(json.dumps(frame))
                    for k, (url, _) in DPI_INPUTS.items():
                        response = client.get(DPI_BASE + url)
                        response.raise_for_status()
                        path = Path(tmp) / k
                        path.write_bytes(response.content)
                        setattr(args, k, path)
                args.modern = root / "dolma3-web"
            with closing(sqlite3.connect(stage)) as db, db:
                populate(
                    db,
                    args.tranco,
                    args.counts,
                    args.labels,
                    args.modern,
                    root / "site-labels.json",
                    root / "reference-pipeline-2026-11-28.json",
                )
            os.link(stage, args.db)  # Publish only a complete DB, never replace an existing one.
        return
    writer = csv.writer(sys.stdout)
    with closing(sqlite3.connect(args.db.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        if args.action == "cohort":
            writer.writerow(("labeled_host", "ranked_host_or_parent", "tranco_rank"))
            writer.writerows(popularity_of_labeled_hosts(db, *args.label, args.limit))
        elif args.action == "rank":
            writer.writerow(("domain" if args.parent else "host", args.by))
            writer.writerows(
                ranked(db, args.by, args.limit, by_parent=args.parent, facet=args.label)
            )
        elif args.action == "estimate":
            writer.writerow(
                (
                    "host",
                    "sample_documents",
                    "shards_with_host",
                    "estimated_web_documents",
                    "standard_error",
                )
            )
            if result := estimate_docs(db, args.host):
                writer.writerow((args.host, *result))
        elif args.action == "join":
            db.row_factory = sqlite3.Row
            offers = json.loads(REFERENCES.read_bytes()) if args.publisher_offers else None
            for path in args.snapshots:
                snap = load_domain_snapshot_json(path.read_text())
                url = snap.target_url or snap.origin
                host = canonical_hostname(urlsplit(url).hostname or "")
                fields = {
                    k: (
                        {"outcome": o.outcome.value, "value": o.value}
                        if (o := snap.observations.get(k)) is not None
                        else {"outcome": "not_recorded"}
                    )
                    for k in args.signal
                }
                print(
                    json.dumps(
                        {
                            "run_id": snap.run_id,
                            "requested_url": url,
                            "requested_host": host,
                            "observed_at": snap.completed_at.isoformat(),
                            "signals": fields,
                            **(
                                {"documented_access": lookup(offers, url)}
                                if offers is not None
                                else {}
                            ),
                            "measures": [
                                dict(r)
                                for r in db.execute(
                                    "SELECT metric,value,source,locator FROM measure "
                                    "WHERE host=? ORDER BY metric,source",
                                    (host,),
                                )
                            ],
                            "labels": [
                                dict(r)
                                for r in db.execute(
                                    "SELECT facet,value,raw,source,locator FROM label "
                                    "WHERE host=? ORDER BY facet,source,locator",
                                    (host,),
                                )
                            ],
                        }
                    )
                )
        else:
            writer.writerow(("field", "value", "source", "row_or_field", "url", "source_sha256"))
            writer.writerows(
                db.execute(
                    """
                SELECT metric,value,source,locator,url,fingerprint FROM measure
                JOIN source ON source.id=measure.source WHERE host=?
                UNION ALL SELECT facet,raw,source,locator,url,fingerprint FROM label
                JOIN source ON source.id=label.source WHERE host=? ORDER BY 1,3,4
            """,
                    (args.host, args.host),
                )
            )


if __name__ == "__main__":
    main()
