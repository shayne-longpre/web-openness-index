import csv
import gzip
import hashlib
import json
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from web_openness.catalogs import parse_tranco
from web_openness.corpus_hosts import source_host
from web_openness.site_catalog import (
    _SCHEMA,
    add_site,
    estimate_docs,
    popularity_of_labeled_hosts,
    ranked,
)

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize(
    ("metadata", "expected"),
    [
        ({"warc_url": "https://A.example.org/page"}, "a.example.org"),
        ({"WARC-Target-URI": "http://example.net/x"}, "example.net"),
        ({"warc_url": "https://example.com", "url": "https://example.com/else"}, "example.com"),
        ({"warc_url": "https://example.org", "url": "https://example.com"}, ""),
        ({"WARC-Target-URI": "http://192.0.2.1/path"}, ""),
        ({"url": "http://[2001:db8::1]/"}, ""),
        ({"url": "/missing-host"}, ""),
    ],
)
def test_corpus_source_is_a_host_not_a_document_id(metadata: dict[str, str], expected: str) -> None:
    assert source_host(metadata) == expected


def test_union_conflicts_unknowns_and_tenants() -> None:
    with closing(sqlite3.connect(":memory:")) as db:
        db.executescript(_SCHEMA)
        db.executemany("INSERT INTO source VALUES(?,?,?)", [(s, "url", "hash") for s in ("a", "b")])
        for host in (
            "www.example.org",
            "api.example.org",
            "example.org",
            "a.github.io",
            "github.io",
            "co.uk",
        ):
            assert add_site(db, host, "a", "1") == host
        assert add_site(db, "s2", "a", "2") is None
        assert add_site(db, "192.0.2.1", "a", "3") is None
        assert db.execute("SELECT parent FROM site WHERE host='a.github.io'").fetchone() == (
            "a.github.io",
        )
        assert db.execute("SELECT parent FROM site WHERE host='github.io'").fetchone() == (None,)
        rows = [
            ("www.example.org", 4, "a"),
            ("www.example.org", 4, "b"),
            ("api.example.org", 6, "a"),
            ("example.org", 9, "a"),
            ("example.org", 10, "b"),
            ("a.github.io", 0, "a"),
        ]
        db.executemany("INSERT INTO measure VALUES(?,'c4_tokens',?,?,'1')", rows)
        db.executemany(
            "INSERT INTO label VALUES(?,'topic','news','News',?,'1')",
            [("www.example.org", "a"), ("www.example.org", "b")],
        )
        assert list(ranked(db, "c4_tokens", 10, by_parent=True)) == [
            ("example.org", 10),
            ("a.github.io", 0),
        ]
        assert list(ranked(db, "c4_tokens", 10, by_parent=True, facet=("topic", "news"))) == [
            ("example.org", 4)
        ]
        assert list(ranked(db, "dolma3_docs", 100_000)) == []
        with pytest.raises(ValueError):
            list(ranked(db, "not_a_metric", 3))
        db.executemany(
            "INSERT INTO measure VALUES(?,'tranco',?,'a','1')",
            [("www.example.org", 15), ("api.example.org", 2), ("github.io", 5)],
        )
        assert list(ranked(db, "tranco", 1, by_parent=True)) == [("example.org", 2)]


def test_unseen_is_not_zero_and_cluster_sampling_error_is_not_doc_sampling_error() -> None:
    with closing(sqlite3.connect(":memory:")) as db:
        db.executescript(_SCHEMA)
        db.execute("INSERT INTO design VALUES(4,2)")
        db.execute("INSERT INTO site VALUES('example.org','example.org')")
        db.execute("INSERT INTO cluster VALUES('example.org',0,10)")
        assert estimate_docs(db, "example.org") == pytest.approx((10, 1, 20, 200**0.5))
        assert estimate_docs(db, "missing.org") is None


def test_committed_dolma_aggregate_conserves_every_document_and_byte() -> None:
    root = ROOT / "validation/dolma3-web"
    manifest = json.loads((root / "manifest.json").read_text())
    with gzip.open(root / "hosts.csv.gz", "rb") as raw:
        assert hashlib.file_digest(raw, "sha256").hexdigest() == manifest["aggregate_sha256"]
    with gzip.open(root / "hosts.csv.gz", "rt", newline="") as handle:
        rows = list(csv.DictReader(handle))
    assert len({r["host"] for r in rows}) == len(rows)
    assert len(manifest["shards"]) == 4 and manifest["population_shards"] == 36936
    assert (
        sum(sum(int(r[f"docs_{i}"]) for i in range(4)) for r in rows)
        + manifest["missing_host_docs"]
        == manifest["documents"]
        == sum(s["documents"] for s in manifest["shards"])
    )
    assert (
        sum(int(r["text_bytes"]) for r in rows) + manifest["missing_host_bytes"]
        == manifest["text_bytes"]
    )


def test_tranco_keeps_published_ranks_when_a_wildcard_is_not_a_site() -> None:
    removed: list[dict[str, object]] = []
    assert parse_tranco(
        b"1,example.org\n2,_wildcard_.ph\n3,example.net", limit=2, exclusions=removed
    ) == [{"domain": "example.org", "rank": 1}, {"domain": "example.net", "rank": 3}]
    assert removed == [{"rank": 2, "placeholder": "_wildcard_.ph"}]


def test_cohort_keeps_label_and_rank_units_separate() -> None:
    with closing(sqlite3.connect(":memory:")) as db:
        db.executescript(_SCHEMA)
        db.execute("INSERT INTO source VALUES('tranco','url','hash')")
        for host in (
            "example.org",
            "news.example.org",
            "shop.example.org",
            "github.io",
            "student.github.io",
        ):
            add_site(db, host, "tranco", "1")
        db.executemany(
            "INSERT INTO measure VALUES(?,'tranco',?,'tranco','1')",
            [("example.org", 2), ("github.io", 1)],
        )
        db.executemany(
            "INSERT INTO label VALUES(?,'topic','news','News','tranco','1')",
            [("news.example.org",), ("student.github.io",)],
        )
        assert list(popularity_of_labeled_hosts(db, "topic", "news", 10)) == [
            ("news.example.org", "example.org", 2)
        ]
