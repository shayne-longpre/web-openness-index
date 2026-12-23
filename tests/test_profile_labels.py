"""Domain context must never need a page capture or promote a weak clue to a fact."""

import gzip
import json
import sqlite3
from contextlib import closing
from importlib import import_module
from pathlib import Path
from typing import Any

import pytest


@pytest.fixture
def labels(monkeypatch: pytest.MonkeyPatch) -> Any:
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1]))
    return import_module("scripts.profile_labels")


def panel(*hosts: str) -> list[dict[str, str]]:
    return [{"host": h, "domain": h.removeprefix("www.")} for h in hosts]


def test_frozen_reviews_do_not_transfer_or_override_holds(labels: Any, tmp_path: Path) -> None:
    rows = labels.labels_for(
        panel("shopify.com", "apnews.com", "shufoo.net", "www.bbc.co.uk"), catalogs=tmp_path
    )
    shop = rows["shopify.com"]
    assert (shop["function"], shop["topic"]) == ("software", "shopping")
    assert shop["evidence"][0]["reference"].startswith("https://www.sec.gov/")
    assert rows["apnews.com"]["evidence"][0]["category"] == "agreement"
    assert rows["shufoo.net"]["status"] == "unknown"  # held in the public review file
    assert rows["bbc.co.uk"]["status"] == "unknown"  # only the apex was reviewed


def test_offline_directory(labels: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = tmp_path / "dirbear-202609.csv.gz"
    with gzip.open(path, "wt") as out:
        out.write(
            "domain,category,tags,build,family_safe\n"
            "sale.org,Shopping,online marketplace|retail,2026.09,1\n"
            "audio.org,Music & Audio,photos|videos,2026.09,1\n"
            "medicine.org,Health,news|services,2026.09,1\n"
            "news.edu,General,adult|fashion|alumni,2026.09,0\n"
            "blog.other.com,Shopping,online shopping,2026.09,1\n"
        )
    targets = panel("www.sale.org", "audio.org", "medicine.org", "news.edu", "other.com")
    with pytest.raises(ValueError, match="Dir Bear"):
        labels.labels_for(targets, catalogs=tmp_path)
    monkeypatch.setattr(labels, "BEAR_SHA", labels.digest(path))
    rows = labels.labels_for(targets, catalogs=tmp_path)
    sale = rows["sale.org"]
    assert (sale["function"], sale["topic"], sale["status"]) == (
        "marketplace",
        "shopping",
        "directory",
    )
    assert sale["evidence"][0]["host"] == "sale.org"
    assert sale["evidence"][0]["tags"] == ["online marketplace", "retail"]
    assert rows["audio.org"]["modalities"] == ["audio", "image", "video"]
    assert rows["medicine.org"]["topic"] == "health"
    assert rows["medicine.org"]["function"] is None
    assert rows["news.edu"]["status"] == "unknown"
    assert rows["news.edu"]["evidence"][0]["category"] == "General"
    assert rows["news.edu"]["evidence"][0]["tags"] == []
    assert rows["other.com"]["evidence"] == []


@pytest.mark.parametrize(
    "category,tag,function,topic",
    [
        ("News & Media", "newspaper", "publisher", "news"),
        ("General", "discussion forums", "forum", None),
        ("General", "software as a service", "software", None),
        ("General", "streaming service", "media", None),
        ("General", "university", "education", None),
        ("Sports", "sports news", "publisher", "sports"),
        ("Gaming", "online games", "games", "games"),
        ("Gaming", "lottery", None, None),
        ("Health", "news about online shopping", None, "health"),
        ("General", "shopping", None, None),
        ("Adult", "adult", None, None),
    ],
)
def test_controlled_terms(
    labels: Any, category: str, tag: str, function: str | None, topic: str | None
) -> None:
    assert labels._directory(category, {tag}) == (function, topic)
    assert labels._directory("General", {"newspaper", "university"}) == (None, None)


def test_resolution_is_per_field_not_last_source_wins(
    labels: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    hipo = tmp_path / "university-directory.json"
    hipo.write_text(json.dumps([{"domains": ["uni.org"], "name": "Example University"}]))
    monkeypatch.setattr(labels, "HIPO_SHA", labels.digest(hipo))
    monkeypatch.setattr(labels, "domain_topics", lambda *_: {"uni.org": ["health"]})
    (tmp_path / "curlie-v1.tar.gz").touch()
    radar = {
        "uni.org": {"observed_at": "2026-12-18", "categories": [{"name": "Health", "id": 1}]},
        "www.other.org": {"observed_at": "2026-12-18", "categories": ["Technology"]},
    }
    rows = labels.labels_for(panel("www.uni.org", "other.org"), radar, catalogs=tmp_path)
    row = rows["uni.org"]
    assert (row["status"], row["topic_basis"], row["topic"]) == ("conflict", "conflict", None)
    assert (row["function"], row["function_basis"]) == ("education", "directory")
    assert {e["source"] for e in row["evidence"]} == {"Cloudflare Radar", "Hipo", "Curlie"}
    assert rows["other.org"]["status"] == "unknown"


def test_reviewed_exact_hosts_and_historical_facets(labels: Any, tmp_path: Path) -> None:
    review = tmp_path / "review.jsonl"
    base = dict(
        kind="site",
        function="publisher",
        topic="news",
        basis="Example newspaper",
        evidence="recognition",
        directory="News & Media",
    )
    review.write_text(
        "\n".join(
            json.dumps(dict(base, host=h, hold=h == "held.org"))
            for h in ("exact.org", "bare.org", "held.org")
        )
    )
    with closing(sqlite3.connect(tmp_path / "research-index.sqlite")) as db:
        db.executescript("""
        CREATE TABLE source(id, fingerprint);
        CREATE TABLE label(host, facet, value, source, locator);
        INSERT INTO source VALUES ('labels','v1'), ('operator:old.org','v2');
        INSERT INTO label VALUES
          ('old.org','service','social_media','labels','1'),
          ('old.org','topic','technology_code','labels','2'),
          ('old.org','service','research_repository','operator:old.org','2026-11-29'),
          ('www.held.org','topic','news','labels','3');
        """)
    targets = panel("www.bare.org", "exact.org", "held.org", "old.org")
    radar = {"exact.org": {"observed_at": "2026-12-17", "categories": ["Shopping"]}}
    rows = labels.labels_for(targets, radar, catalogs=tmp_path, reviewed=review)
    assert rows["bare.org"]["status"] == rows["held.org"]["status"] == "unknown"
    assert rows["exact.org"]["function"] == "publisher"
    assert rows["exact.org"]["status"] == "reviewed"
    assert rows["exact.org"]["function_disagreement"]
    assert rows["exact.org"]["topic_disagreement"]
    old = rows["old.org"]
    assert (old["function"], old["function_basis"]) == ("research", "reviewed")
    assert (old["topic"], old["topic_basis"]) == ("technology", "historical")
    assert old["status"] == "historical"
    assert old["function_disagreement"] and not old["topic_disagreement"]
    with pytest.raises(ValueError, match="one target"):
        labels.labels_for(panel("bare.org", "www.bare.org"), catalogs=tmp_path)
    with pytest.raises(ValueError, match="one target"):
        labels.labels_for([{"host": "a.github.io", "domain": "github.io"}], catalogs=tmp_path)


def test_wikidata_enters_the_same_resolution(
    labels: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    entry = dict(
        host="www.lab.org",
        source="Wikidata",
        version="2026-12-19",
        basis="directory",
        function="research",
        topic=None,
        category="Q123",
        instance_of="Q321",
    )
    monkeypatch.setattr(labels, "evidence_for", lambda *_: [entry])
    radar = {"lab.org": {"categories": ["Health"], "observed_at": "2026-12-19"}}
    row = labels.labels_for(panel("www.lab.org"), radar, catalogs=tmp_path)["lab.org"]
    assert (row["function"], row["topic"], row["status"]) == ("research", "health", "directory")
    assert row["evidence"][0] == entry
