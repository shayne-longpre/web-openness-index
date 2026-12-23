"""The bulk archive reader isolates each release and requires exact public URLs."""

import gzip
import json
from hashlib import sha256
from importlib import import_module
from pathlib import Path
from types import ModuleType

import httpx
import pytest


@pytest.fixture
def archive(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1]))
    return import_module("scripts.pilot_archive")


def test_block_match_requires_actual_host_scheme_and_path(archive: ModuleType) -> None:
    url = "https://www.example.com/"
    blocks = archive.blocks(
        ["www.example.com"],
        [
            b"com,example)/ 20261201\tcdx-00001.gz\t12\t34\t1",
            b"com,example)/price 20261205\tcdx-00001.gz\t46\t87\t2",
        ],
    )
    assert list(blocks.values()) == [{url}, {url + "robots.txt"}]
    file = "crawl-data/CC-MAIN-2026-51/segments/123.1/warc/CC-MAIN-12-13-14.warc.gz"
    urls = [url, url, "https://example.com/", url + "index", url + "?x", "http://www.example.com/"]
    raw = "".join(
        f"com,example)/ 2026120{i}120000 "
        + json.dumps({"url": address, "status": "200", "filename": file, "digest": "hash"})
        + "\n"
        for i, address in enumerate(urls, 1)
    )
    results = archive.matches(gzip.compress(raw.encode()), {url})
    assert list(results) == [url]
    assert results[url]["timestamp"] == "20261202120000"
    assert not archive.matches(gzip.compress(raw.replace("2026-51", "2026-01").encode()), {url})


@pytest.mark.parametrize("status,span", [(200, "bytes 3-5/25"), (206, "bytes 0-2/25")])
async def test_range_required_without_redirects(
    archive: ModuleType, status: int, span: str
) -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        assert request.url.host == "data.commoncrawl.org"
        assert request.headers["range"] == "bytes=3-5"
        return httpx.Response(status, headers={"content-range": span}, content=b"abc")

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
        bucket = archive.Bucket(client)
        with pytest.raises(ValueError, match="archive path"):
            await bucket.read("https://example.com/", 3, 3)
        with pytest.raises(ValueError, match="out-of-bounds"):
            await bucket.read(archive.DECEMBER.base + "cdx-00001.gz", -1, 10)
        with pytest.raises(ValueError, match="archive response"):
            await bucket.read(archive.DECEMBER.base + "cdx-00001.gz", 3, 3)


async def test_cannot_read_another_release(archive: ModuleType) -> None:
    nov, dec = archive.NOVEMBER, archive.DECEMBER
    warc = "crawl-data/CC-MAIN-2026-47/segments/123.1/warc/CC-MAIN-12-13-14.warc.gz"
    url = "https://example.com/"
    record = {"url": url, "filename": warc, "digest": "abc", "status": "200"}
    block = gzip.compress(f"com,example)/ 20261107123456 {json.dumps(record)}\n".encode())
    assert archive.matches(block, {url}, nov)[url]["timestamp"] == "20261107123456"
    assert not archive.matches(block, {url}, dec)
    assert not archive.matches(block, {"https://www.example.com/"}, nov)
    for source, path in [
        (dec, warc),
        (nov, dec.base + "cdx-00001.gz"),
        (nov, warc.replace("123.1", "..")),
    ]:
        with pytest.raises(ValueError, match="archive path"):
            await archive.Bucket(None, source).read(path, 0, 12)


def test_index_diagnostics_do_not_require_or_claim_a_verified_body(
    archive: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(archive, "OUT", tmp_path)
    monkeypatch.setattr(archive, "inventory", lambda _: ["www.example.com"])
    release = archive.NOVEMBER
    folder = release.cache / "index"
    folder.mkdir(parents=True)
    page = "https://www.example.com/"
    rules = page + "robots.txt"
    file = "crawl-data/CC-MAIN-2026-47/segments/123.1/robotstxt/CC-MAIN-12-13-14.warc.gz"
    entry = {"url": rules, "status": "403", "filename": file, "timestamp": "20261107123456"}
    entries = {rules: entry, page: dict(entry, url=page, status="302")}
    block = json.dumps({"wanted": [page, rules], "entries": entries})
    path = folder / "one.json"
    path.write_text(block)
    assert archive.index_outcomes(release) == {
        "www.example.com": {
            "page": {"status": 302, "at": "2026-11-07T12:34:56+00:00"},
            "rules": {"status": 403, "at": "2026-11-07T12:34:56+00:00"},
        }
    }
    assert not archive.record_plan(release)
    for location, expected in [
        ("https://a.org/", "a.org"),
        ("https://a.org/?secret", None),
        ("https://a.org/robots.txt", None),
    ]:
        path.write_text(block.replace('"302"', f'"302", "redirect": "{location}"'))
        public = archive.index_outcomes(release)
        assert "redirect_host" not in public["www.example.com"]["page"]
        private = archive.index_outcomes(release, include_redirect_sites=True)
        assert private["www.example.com"]["page"].get("redirect_host") == expected
        assert "secret" not in json.dumps(private)
    for old, new in [
        ("www.example.com", "example.com"),
        ("https:", "http:"),
        ("robots.txt", "elsewhere"),
        ("2026-47", "2026-51"),
        ("20261107", "20261207"),
        ("123456", "126056"),
        ("123456", "13456"),
        ("403", "600"),
    ]:
        path.write_text(block.replace(old, new))
        with pytest.raises(ValueError):
            archive.index_outcomes(release)
    path.write_text(block)
    (folder / "duplicate.json").write_text(block)
    with pytest.raises(ValueError, match="duplicate"):
        archive.index_outcomes(release)


def test_frozen_november_inventory_and_separate_reports(
    archive: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(archive, "OUT", tmp_path)
    rows = [
        {"sample": key + ".com", "review": review, "measured": int(key == "current")}
        for key, review in [
            ("current", "eligible"),
            ("declined", "opt_out"),
            ("dec", "archive_only"),
            ("partial", "prior_sample"),
            ("missing", "screened_out"),
        ]
    ]
    targets = [{"host": r["sample"], "review_status": r["review"]} for r in rows]
    monkeypatch.setattr(archive.crux_pilot, "plan", lambda: (targets, {}))
    matrix = tmp_path / "matrix.jsonl"
    matrix.write_text("\n".join(map(json.dumps, rows)))
    history = tmp_path / "history.jsonl"
    prior = []
    for host, status in [("dec.com", "no_evidence"), ("partial.com", "partial")]:
        item = {"host": host, "release": archive.DECEMBER.crawl, "cells": {"x": {"status": status}}}
        prior.append(json.dumps({"sample": host, "captures": {"rules": item}}))
    history.write_text("\n".join(prior))
    digest = sha256(b"partial.com\nmissing.com\n").hexdigest()
    nov = archive.Release(archive.NOVEMBER.crawl, "unused", digest)
    monkeypatch.setattr(archive, "NOVEMBER", nov)
    nov.cache.mkdir()
    assert archive.inventory(nov, freeze=True) == ["partial.com", "missing.com"]
    rows[-1]["measured"] = 3  # A better current measurement must not drop the old receipt.
    matrix.write_text("\n".join(map(json.dumps, rows)))
    assert archive.inventory(nov) == ["partial.com", "missing.com"]
    monkeypatch.setattr(archive, "record_plan", lambda _: {"https://partial.com/": {"digest": "x"}})
    (nov.cache / "records").mkdir()
    item = {
        "host": "partial.com",
        "kind": "page",
        "release": nov.crawl,
        "digest": "x",
        "outcome": "measured",
        "cells": {"x": {"status": "observed"}},
    }
    (nov.cache / "records/a.json").write_text(json.dumps(item))
    counts = archive.report(nov)
    assert counts["only_historical"] == 1 and counts["neither"] == 1  # opt-out remains unknown
    assert history.read_text() == "\n".join(prior)
    assert json.loads((tmp_path / "history-2026-47.jsonl").read_text())["sample"] == "partial.com"
    (nov.cache / "inventory.txt").write_text("declined.com\n")
    with pytest.raises(ValueError, match="sample changed"):
        archive.inventory(nov)
