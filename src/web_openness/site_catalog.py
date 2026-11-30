"""Local research catalog. Import on exact hosts; grouping never transfers labels."""

import csv
import gzip
import hashlib
import json
import math
import re
import sqlite3
import statistics
from collections.abc import Iterator
from pathlib import Path

from web_openness.domains import canonical_hostname, registrable_domain, suffix_apex

DPI_REV = "ce6662deccf011574427b6f112df479d261960b8"
DPI_BASE = f"https://raw.githubusercontent.com/Data-Provenance-Initiative/Data-Provenance-Collection/{DPI_REV}/src/"
DPI_INPUTS = {
    "counts": (
        "analysis/data/pretrain_data/relevant_url_token_counts.csv",
        "734eebc90acd58b1c05d8caab1a0b8072770ba69d71a58b6a0ad807580bece4b",
    ),
    "labels": (
        "web_analysis/data/_top_2000_c4_token_and_urlcounts%20-%20top_2000_c4_token_and_urlcounts.csv",
        "f703dc3faf0848e7ce5093c84452b04b5ce250471226d09aaf1d41099bdf42b0",
    ),
}
METRICS = {
    "tranco",
    "c4_tokens",
    "c4_urls",
    "rf_tokens",
    "dolma_tokens",
    "dolma3_docs",
    "dolma3_bytes",
}
_SERVICE = {
    "Encyclopedia/Database": "reference_database",
    "Periodicals": "periodical",
    "Social Media": "social_media",
    "Ecommerce": "commerce",
    "Company website": "company_website",
}
_SCHEMA = """
PRAGMA foreign_keys=ON;
CREATE TABLE source(id TEXT PRIMARY KEY, url TEXT NOT NULL, fingerprint TEXT NOT NULL);
CREATE TABLE site(host TEXT PRIMARY KEY, parent TEXT);
CREATE TABLE excluded(source TEXT REFERENCES source, raw TEXT, locator TEXT, reason TEXT);
CREATE TABLE measure(host TEXT REFERENCES site, metric TEXT, value INTEGER NOT NULL CHECK(value>=0),
 source TEXT REFERENCES source, locator TEXT, PRIMARY KEY(host,metric,source));
CREATE TABLE label(host TEXT REFERENCES site, facet TEXT, value TEXT, raw TEXT,
 source TEXT REFERENCES source, locator TEXT, PRIMARY KEY(host,source,locator,facet));
CREATE INDEX facet_filter ON label(facet,value,host);
CREATE INDEX rank_metric ON measure(metric,host,value);
CREATE TABLE design(population INTEGER, sampled INTEGER);
CREATE TABLE cluster(host TEXT REFERENCES site, shard INTEGER, docs INTEGER CHECK(docs>0),
 PRIMARY KEY(host,shard));
"""


def digest(path: Path) -> str:
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def add_site(db: sqlite3.Connection, raw: str, source: str, locator: str) -> str | None:
    try:
        host = canonical_hostname(raw)
        # Private PSL apexes (e.g. github.io) are real hosts but not tenant parents.
        try:
            parent: str | None = registrable_domain(host)
        except ValueError:
            if not suffix_apex(host):
                raise
            parent = None
    except ValueError:
        db.execute(
            "INSERT INTO excluded VALUES(?,?,?,?)",
            (source, raw, locator, "not a recognized website host"),
        )
        return None
    db.execute("INSERT OR IGNORE INTO site VALUES(?,?)", (host, parent))
    return host


def _measure(
    db: sqlite3.Connection, host: str, key: str, raw: str | int, src: str, loc: str
) -> None:
    if raw != "":
        db.execute("INSERT INTO measure VALUES(?,?,?,?,?)", (host, key, int(raw), src, loc))


def _label(db: sqlite3.Connection, host: str, facet: str, raw: str, src: str, loc: str) -> None:
    if not raw.strip():
        return
    value = _SERVICE.get(raw) if facet == "service" else None
    value = value or re.sub(r"[^\w]+", "_", raw.strip().casefold()).strip("_")
    db.execute("INSERT INTO label VALUES(?,?,?,?,?,?)", (host, facet, value, raw, src, loc))


def import_dpi(db: sqlite3.Connection, path: Path, kind: str) -> None:
    url, expected = DPI_INPUTS[kind]
    if digest(path) != expected:
        raise ValueError(f"unexpected pinned DPI {kind} digest")
    db.execute("INSERT INTO source VALUES(?,?,?)", (kind, DPI_BASE + url, expected))
    with path.open(newline="", encoding="utf-8") as handle:
        for n, row in enumerate(csv.DictReader(handle), 2):
            loc = str(n)
            host = add_site(db, row["url" if kind == "counts" else "Domain"], kind, loc)
            if host is None:
                continue
            if kind == "counts":
                for k in ("c4_tokens", "rf_tokens", "dolma_tokens"):
                    _measure(db, host, k, row[k], kind, loc)
            else:
                for col, key in (("Total Tokens", "c4_tokens"), ("URL Appearances", "c4_urls")):
                    _measure(db, host, key, row[col], kind, loc)
                for col, facet in (
                    ("Content Domain I", "topic"),
                    ("Content Domain II", "topic"),
                    ("Content Domain III", "topic"),
                    ("Content Domain (other)", "topic_detail"),
                    ("Type of service", "service"),
                    ("Type of service (Other)", "service_detail"),
                    ("User Content", "user_content"),
                ):
                    _label(db, host, facet, row[col], kind, f"{loc}:{col}")


def populate(
    db: sqlite3.Connection,
    tranco: Path,
    counts: Path,
    labels: Path,
    modern: Path,
    reviews: Path,
    radar: Path,
) -> None:
    db.executescript(_SCHEMA)
    rank = json.loads(tranco.read_bytes())
    db.execute(
        "INSERT INTO source VALUES(?,?,?)",
        ("tranco", rank["metadata"]["download"], rank["download_sha256"]),
    )
    for row in rank.get("excluded_placeholders", []):
        db.execute(
            "INSERT INTO excluded VALUES(?,?,?,?)",
            ("tranco", row["placeholder"], str(row["rank"]), "wildcard placeholder"),
        )
    for row in rank["rows"]:
        loc = str(row["rank"])
        if host := add_site(db, row["domain"], "tranco", loc):
            _measure(db, host, "tranco", row["rank"], "tranco", loc)
    for kind, path in (("counts", counts), ("labels", labels)):
        import_dpi(db, path, kind)
    pilot = json.loads((modern / "manifest.json").read_bytes())
    aggregate = modern / "hosts.csv.gz"
    with gzip.open(aggregate, "rb") as raw:
        if hashlib.file_digest(raw, "sha256").hexdigest() != pilot["aggregate_sha256"]:
            raise ValueError("wrong Dolma 3 aggregate")
    sampled = len(pilot["shards"])
    if not 2 <= sampled <= pilot["population_shards"]:
        raise ValueError("invalid shard sampling design")
    db.execute("INSERT INTO design VALUES(?,?)", (pilot["population_shards"], sampled))
    db.execute(
        "INSERT INTO source VALUES(?,?,?)", ("dolma3", pilot["tree_url"], pilot["aggregate_sha256"])
    )
    with gzip.open(aggregate, "rt", newline="", encoding="utf-8") as handle:
        for n, row in enumerate(csv.DictReader(handle), 2):
            loc = str(n)
            if host := add_site(db, row["host"], "dolma3", loc):
                values = [int(row[f"docs_{i}"]) for i in range(sampled)]
                if any(v < 0 for v in values):
                    raise ValueError("negative shard count")
                db.executemany(
                    "INSERT INTO cluster VALUES(?,?,?)",
                    ((host, i, v) for i, v in enumerate(values) if v),
                )
                docs = sum(values)
                _measure(db, host, "dolma3_docs", docs, "dolma3", loc)
                _measure(db, host, "dolma3_bytes", row["text_bytes"], "dolma3", loc)
    reviewed = json.loads(reviews.read_bytes())
    for site in reviewed["sites"]:
        src = "operator:" + site["host"]
        db.execute("INSERT INTO source VALUES(?,?,?)", (src, site["url"], digest(reviews)))
        host = add_site(db, site["host"], src, reviewed["reviewed_on"])
        if host is None:
            raise ValueError("invalid host in reviewed labels")
        for facet, value in site["labels"].items():
            _label(db, host, facet, value, src, reviewed["reviewed_on"])
    for r in json.loads(radar.read_bytes())["categories"]:
        src = "radar:" + r["domain"]
        url = "https://api.cloudflare.com/client/v4/radar/ranking/domain/" + r["domain"]
        db.execute("INSERT INTO source VALUES(?,?,?)", (src, url, r["response_sha256"]))
        host = add_site(db, r["domain"], src, "details_0")
        if host:
            for c in r["result"]["details_0"]["categories"]:
                _label(db, host, "directory_category", c["name"], src, str(c["id"]))


def ranked(
    db: sqlite3.Connection,
    metric: str,
    limit: int,
    *,
    by_parent: bool = False,
    facet: tuple[str, str] | None = None,
) -> Iterator[tuple[str, int]]:
    if metric not in METRICS or not 1 <= limit <= 1_000_000:
        raise ValueError("unknown metric or invalid limit")
    # Agreeing copies count once. Conflicting values are not eligible for this rank.
    # If filtering a domain rollup, sum only the hosts actually carrying the label.
    key = "parent" if by_parent else "host"
    agg, order = ("min", "asc") if metric == "tranco" else ("sum", "desc")
    where = (
        "AND EXISTS(SELECT 1 FROM label l WHERE l.host=s.host AND facet=? AND l.value=?)"
        if facet
        else ""
    )
    yield from db.execute(
        f"""
        WITH one AS (SELECT host,min(value) value FROM measure WHERE metric=?
                     GROUP BY host HAVING min(value)=max(value))
        SELECT s.{key},{agg}(one.value) AS score FROM one JOIN site s USING(host)
        WHERE s.{key} IS NOT NULL {where} GROUP BY s.{key}
        ORDER BY score {order},s.{key} ASC LIMIT ?
    """,
        (metric, *(facet or ()), limit),
    )


def estimate_docs(db: sqlite3.Connection, host: str) -> tuple[int, int, float, float] | None:
    """Design-based total and its standard error, for an observed exact host only."""
    population, n = db.execute("SELECT population,sampled FROM design").fetchone()
    observed = dict(db.execute("SELECT shard,docs FROM cluster WHERE host=?", (host,)))
    if not observed:
        return None
    clusters = [observed.get(i, 0) for i in range(n)]
    mean = statistics.mean(clusters)
    se = population * math.sqrt((1 - n / population) * statistics.variance(clusters) / n)
    return sum(clusters), len(observed), population * mean, se


def popularity_of_labeled_hosts(
    db: sqlite3.Connection, facet: str, value: str, limit: int
) -> Iterator[tuple[str, str, int]]:
    """Attach a published rank to a labeled host; never transfer a label to a sibling."""
    if not 1 <= limit <= 1_000_000:
        raise ValueError("invalid limit")
    yield from db.execute(
        """
        SELECT s.host,coalesce(e.host,p.host),coalesce(e.value,p.value) AS score
        FROM site s
        LEFT JOIN measure e ON e.host=s.host AND e.metric='tranco' AND e.source='tranco'
        LEFT JOIN measure p ON p.host=s.parent AND p.metric='tranco' AND p.source='tranco'
        WHERE EXISTS (SELECT 1 FROM label l WHERE l.host=s.host AND l.facet=? AND l.value=?)
          AND coalesce(e.host,p.host) IS NOT NULL
        ORDER BY score,s.host LIMIT ?
    """,
        (facet, value, limit),
    )
