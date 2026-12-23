"""A front-door hint can resolve a routing failure, never a refusal."""

from importlib import import_module
from pathlib import Path
from typing import Any

import pytest

HOST = "sample.org"
ROOT = "https://sample.org/"
WWW = "https://www.sample.org/"
HINT = {"url": WWW, "sources": ["crux"]}
RULES = {"host": HOST, "rules": "redirect", "end": "rules_unknown", "status": [301]}
LAST = {
    "url": ROOT + "robots.txt",
    "status": 301,
    "error": "TooManyRedirects",
    "headers": {},
    "truncated": False,
}


@pytest.fixture
def follow(monkeypatch: pytest.MonkeyPatch) -> Any:
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1]))
    return import_module("scripts.wave_followup")


def test_known_root_requires_safe_unambiguous_history(follow: Any) -> None:
    assert follow.select(HOST, [RULES], LAST, HINT)["entry"] == WWW
    for outcome in ("excluded", "opt_out", "held_archive_only", "interrupted"):
        earlier = {**RULES, "end": outcome}
        assert follow.select(HOST, [earlier, RULES], LAST, HINT) is None
    for outcome in ("html", "challenge_or_ambiguous", "other_http"):
        page = {**RULES, "end": "home", "home": {"result": outcome}}
        assert follow.select(HOST, [page, RULES], LAST, HINT) is None
    assert follow.select(HOST, [RULES], {**LAST, "truncated": True}, HINT) is None
    challenged = {**LAST, "headers": {"cf-mitigated": "challenge"}}
    assert follow.select(HOST, [RULES], challenged, HINT) is None
    with pytest.raises(ValueError, match="outside"):
        follow.select(HOST, [RULES], LAST, {**HINT, "url": "https://other.org/"})


def test_old_address_failure_needs_a_distinct_no_address_check(follow: Any) -> None:
    row = {**RULES, "rules": "URLSafetyError", "status": [None]}
    last = {**LAST, "status": None, "error": "URLSafetyError"}
    for code in (None, "NonPublicAddress", "DNSTimeout", "opt_out"):
        assert follow.select(HOST, [row], last, HINT, address=code) is None
    assert follow.select(HOST, [row], last, HINT, address="DNSNoAddress")["entry"] == WWW


def test_larger_capture_and_longer_wait_are_narrow_exceptions(follow: Any) -> None:
    row = {"host": HOST, "end": "home", "rules": "parsed", "status": [200, 200]}
    last = {**LAST, "url": ROOT, "status": 200, "error": None, "truncated": True}
    partial = {**row, "home": {"result": "truncated"}}
    assert follow.select(HOST, [partial], last, None) is None
    html = {**last, "headers": {"content-type": "text/html"}}
    assert follow.select(HOST, [partial], html, None)["config"].max_response_bytes == 4_000_000
    wait = {**row, "home": {"result": "DomainDeferred"}, "status": [200, None]}
    last = {**last, "status": None, "error": "DomainDeferred", "truncated": False}
    assert follow.select(HOST, [{**wait, "default_delay": "600"}], last, None) is None
    job = follow.select(HOST, [{**wait, "default_delay": "60"}], last, None)
    assert job["config"].max_politeness_wait_seconds >= 60
    assert job["config"].transient_retry_limit == job["config"].max_redirects == 0
