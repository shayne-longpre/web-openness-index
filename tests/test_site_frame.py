"""Directory hints are not observations or permission to retry a blocked page."""

import hashlib
import json
import lzma
from importlib import import_module
from pathlib import Path
from typing import Any

import pytest


@pytest.fixture
def frame(monkeypatch: pytest.MonkeyPatch) -> Any:
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1]))
    return import_module("scripts.site_frame")


def target(host: str, kind: str = "site") -> dict[str, Any]:
    return {"host": host, "review": {"candidate_kind": kind}}


def test_browser_export_keeps_only_exact_https_origins(frame: Any, tmp_path: Path) -> None:
    digest = hashlib.sha256()
    for rank in frame.CRUX_BANDS:
        lines = {
            1000: "https://www.example.org\nhttp://example.org\nhttps://example.org.bad\n",
            5000: "https://other.org\nhttps://www.other.org\nhttps://img.example.org\n",
        }.get(rank, "")
        blob = lzma.compress(lines.encode())
        digest.update(blob)
        (tmp_path / f"{rank}.txt.xz").write_bytes(blob)
    names = ["example.org", "other.org"]
    matches = frame.crux_roots(names, tmp_path, checksum=digest.hexdigest())
    assert matches["example.org"] == {"https://www.example.org/": 1000}
    assert len(matches["other.org"]) == 2
    selected = frame.candidate_roots(
        [target(h) for h in names], {h: [miss(h)] for h in names}, crux=matches
    )
    assert list(selected) == ["example.org"]
    with pytest.raises(ValueError, match="changed CrUX"):
        frame.crux_roots(names, tmp_path, checksum="bad")
    extra = lzma.compress(b"https://example.org\nhttps://img.other.org\nhttps://foreign.org\n")
    (tmp_path / "5000000.txt.xz").write_bytes(extra)
    assert frame.crux_roots(
        names, tmp_path, checksum=hashlib.sha256(extra).hexdigest(), bands=(5000000,)
    ) == {"example.org": {"https://example.org/": 5000000}}


def miss(host: str, rules: str = "redirect") -> dict[str, Any]:
    status = 301 if rules == "redirect" else None
    return {"host": host, "end": "rules_unknown", "rules": rules, "status": [status]}


def test_frozen_kinds_include_missing_and_count_repeat_visits_once(frame: Any) -> None:
    targets = [target("a.org"), target("b.org", "infrastructure"), {"host": "c.org"}]
    html = {"host": "www.a.org", "rules": "parsed", "home": {"result": "html"}}
    rows = {"a.org": [miss("a.org"), html, html], "b.org": [{"host": "b.org", "rules": "missing"}]}
    assert frame.breakdown(targets, rows) == {
        "site": {"total": 1, "responded": 1, "rules": 1, "html": 1},
        "infrastructure": {"total": 1, "responded": 0, "rules": 1, "html": 0},
        "unknown": {"total": 1, "responded": 0, "rules": 0, "html": 0},
    }
    with pytest.raises(ValueError, match="duplicate"):
        frame.breakdown(targets * 2, rows)
    with pytest.raises(ValueError, match="unplanned"):
        frame.breakdown(targets, {**rows, "d.org": []})
    with pytest.raises(ValueError, match="outside"):
        frame.breakdown(targets, {"a.org": [{"host": "www.b.org"}]})


def test_require_explicit_https_root_and_keep_provenance(frame: Any, tmp_path: Path) -> None:
    hosts = ["a.org", "b.org", "c.org", "d.org", "e.org", "f.org", "g.org", "github.io"]
    statements = [
        {"host": host, "url": url, "item": "Q1"}
        for host, url in [
            ("a.org", "https://www.a.org"),
            ("b.org", "http://www.b.org/"),
            ("c.org", "https://www.c.org/?token=x"),
            ("d.org", "https://www.e.org/"),
            ("e.org", "https://www.e.org/"),
            ("e.org", "https://e.org/"),
            ("f.org", "https://www.f.org//"),
            ("github.io", "https://www.github.io/"),
        ]
    ]
    wd = tmp_path / "wikidata.jsonl"
    wd.write_text(json.dumps({"hosts": hosts, "statements": statements}))
    directory = tmp_path / "universities.json"
    directory.write_text(
        json.dumps(
            [
                {
                    "domains": ["a.org", "g.org"],
                    "web_pages": ["https://www.a.org/", "https://www.g.org/"],
                }
            ]
        )
    )
    obs = {host: [miss(host, "URLSafetyError")] for host in hosts}
    assert frame.candidate_roots(
        list(map(target, hosts)), obs, wikidata=[wd], universities=directory
    ) == {
        "a.org": {"url": "https://www.a.org/", "sources": ["university-directory", "wikidata:Q1"]},
        "g.org": {"url": "https://www.g.org/", "sources": ["university-directory"]},
    }


def test_no_alias_search_after_hold_or_policy_response(frame: Any, tmp_path: Path) -> None:
    host = "example.org"
    directory = tmp_path / "universities.json"
    directory.write_text(
        json.dumps([{"domains": [host], "web_pages": ["https://www.example.org"]}])
    )

    def offers(*observations: dict[str, Any], kind: str = "site") -> Any:
        return frame.candidate_roots(
            [target(host, kind)], {host: list(observations)}, universities=directory
        )

    for rules in ("redirect", "ConnectTimeout", "ConnectError"):
        assert offers(miss(host, rules))
    for kind in ("infrastructure", "shared", "unknown"):
        assert not offers(miss(host), kind=kind)
    for end in ("held_archive_only", "excluded", "opt_out", "interrupted"):
        assert not offers({**miss(host), "end": end})
    for rules in ("parsed", "missing", "other_http", "challenge_or_ambiguous", "unrecognized"):
        assert not offers(miss(host, rules))
    for status in (403, 429, 503):
        assert not offers({**miss(host), "status": [status]})
    assert not offers(miss(host), miss("www.example.org"))
    assert not offers(miss(host), {**miss(host), "home": {"result": "html"}})
    assert not offers()
