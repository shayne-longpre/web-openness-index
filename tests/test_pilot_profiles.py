"""No site access or existing local catalogs are required to build sample context."""

import json
import sqlite3
from importlib import import_module
from pathlib import Path
from types import ModuleType
from typing import Any

import httpx
import pytest

from web_openness.site_catalog import _SCHEMA, digest


@pytest.fixture
def profiles(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1]))
    return import_module("scripts.pilot_profiles")


def target() -> dict[str, Any]:
    return dict(
        host="www.example.co.uk",
        domain="example.co.uk",
        review_status="archive_only",
        probability=0.25,
        rank_upper=5000,
        stratum_upper=10000,
        origin_buckets={"www.example.co.uk": 5000},
    )


def test_build_reference_only(
    profiles: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fail(*args: Any, **kwargs: Any) -> None:
        pytest.fail("no requests or credential access")

    monkeypatch.setattr(httpx.Client, "send", fail)
    monkeypatch.setattr(profiles.radar_audit, "cloudflare_token", fail)
    t = target()
    rows, sources = profiles.build([t], folder=tmp_path, reviewed=tmp_path / "none")
    assert not sources["corpus_sources"] and sources["tranco"] is None
    (row,) = rows
    assert row["namespace"]["country_code"] == "GB" and row["review"] == "archive_only"
    assert row["tranco_status"] == "source_unavailable"
    assert row["labels"]["status"] == "unknown" and row["radar"] is None
    assert row["crux"]["rank_upper"] == 5000 and row["crux"]["probability"] == 0.25
    assert all(value is None for value in row["corpus"].values())
    with pytest.raises(ValueError, match="duplicate"):
        profiles.build([t, t], folder=tmp_path)
    with pytest.raises(ValueError, match="origin"):
        profiles.build([dict(t, rank_upper=1000)], folder=tmp_path)


def test_rank_not_inherited_or_renumbered(profiles: ModuleType, tmp_path: Path) -> None:
    path = tmp_path / "list"
    path.write_text("1,github.io\n3,other.co.uk\n4,www.example.com\n")
    wanted = {"other.co.uk", "bob.github.io", "example.com"}
    assert profiles.ranks(path, wanted, digest(path)) == {"other.co.uk": 3}
    with pytest.raises(ValueError, match="Tranco"):
        profiles.ranks(path, wanted)


def test_domain_counts_do_not_double_count_or_impute(profiles: ModuleType, tmp_path: Path) -> None:
    path = tmp_path / "counts.sqlite"
    db = sqlite3.connect(path)
    db.executescript(_SCHEMA)
    db.executescript("""
        INSERT INTO source VALUES ('a','url','hash'),('b','url','hash');
        INSERT INTO site VALUES ('www.example.com','example.com'),
                                ('news.example.com','example.com');
        INSERT INTO measure VALUES
        ('www.example.com','c4_tokens',3,'a','1'),('www.example.com','c4_tokens',3,'b','2'),
        ('news.example.com','c4_tokens',7,'a','2'),('news.example.com','rf_tokens',0,'a','3'),
        ('news.example.com','dolma_tokens',2,'a','4'),('news.example.com','dolma_tokens',3,'b','5');
    """)
    db.close()
    totals, source = profiles.corpus_counts(path, {"example.com", "other.com"})
    assert set(source) == {"a", "b"}
    assert totals["example.com"]["c4_tokens"] == 10
    assert totals["example.com"]["rf_tokens"] == 0
    assert totals["example.com"]["dolma_tokens"] is None
    assert totals["other.com"]["rf_tokens"] is None


def test_radar_cache_only_real_misses(
    profiles: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    radar = profiles.radar_audit
    asked = []

    def lookup(domain: str) -> None:
        asked.append(domain)
        code = 404 if domain == "absent.org" else 429
        httpx.Response(
            code, request=httpx.Request("GET", "https://example.org/")
        ).raise_for_status()

    client = type("Stub", (), {"domain": staticmethod(lookup)})()
    monkeypatch.setattr(radar, "cloudflare_token", lambda **_: "dummy")
    monkeypatch.setattr(radar, "ReferenceClient", lambda *_: client)
    batch = ["absent.org", "limited.org", "unused.org"]
    radar.fill(tmp_path, batch, limit=1)
    with pytest.raises(httpx.HTTPStatusError):
        radar.fill(tmp_path, batch, limit=3)
    assert asked == ["absent.org", "limited.org"]
    assert radar.cached(tmp_path, batch)["absent.org"]["status"] == "not_listed"
    assert not (tmp_path / "limited.org.json").exists()
    data = json.loads((tmp_path / "absent.org.json").read_bytes())
    (tmp_path / "unused.org.json").write_text(json.dumps(data))
    with pytest.raises(ValueError, match="mismatched"):
        radar.cached(tmp_path, batch)
