"""Final-wave decisions use only the reviewed history and the matching receipt."""

from importlib import import_module
from pathlib import Path
from typing import Any

import pytest

HOST = "example.org"
ROOT = "https://example.org/"
WWW = "https://www.example.org/"
HINT = {"url": WWW, "sources": ["crux", "sitemap"]}
REDIRECT = {"host": HOST, "rules": "redirect", "end": "rules_unknown", "status": [301]}
RECEIPT = {
    "url": ROOT + "robots.txt",
    "status": 301,
    "headers": {},
    "truncated": False,
    "error": "TooManyRedirects",
}


@pytest.fixture
def review(monkeypatch: pytest.MonkeyPatch) -> Any:
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1]))
    return import_module("scripts.wave_review")


def choose(
    review: Any,
    row: dict[str, Any] = REDIRECT,
    receipt: dict[str, Any] = RECEIPT,
    *,
    prior: dict[str, Any] | None = None,
    recent: bool = False,
    candidate: dict[str, Any] | None = None,
    dns: str | None = None,
) -> Any:
    rows = [prior, row] if prior else [row]
    return review.select(HOST, rows, receipt, recent=recent, candidate=candidate, dns=dns)


def page(result: str, status: int | None) -> dict[str, Any]:
    return {
        "host": HOST,
        "end": "home",
        "rules": "parsed",
        "home": {"result": result},
        "status": [200, status],
    }


@pytest.mark.parametrize(
    "earlier",
    [
        *(
            {**REDIRECT, "end": end}
            for end in (
                "held_archive_only",
                "opt_out",
                "excluded",
                "landing_excluded",
                "interrupted",
            )
        ),
        {**REDIRECT, "rules": "challenge_or_ambiguous", "status": [202]},
        {**REDIRECT, "rules": "unrecognized", "status": [200]},
        {**REDIRECT, "redirect_stop": "account_path"},
        {**REDIRECT, "rules": "other_http", "status": [403]},
        page("other_http", 429),
        page("challenge_or_ambiguous", 403),
        page("html", 200),
    ],
)
def test_old_stops_win_over_new_redirect_and_directory_hint(
    review: Any,
    earlier: dict[str, Any],
) -> None:
    assert choose(review, prior=earlier, candidate=HINT) is None


@pytest.mark.parametrize("status", [401, 402, 403, 407, 429, 451])
def test_status_survives_body_read_failure(review: Any, status: int) -> None:
    row = {**REDIRECT, "rules": "ReadTimeout", "status": [status]}
    last = {**RECEIPT, "status": status, "error": "ReadTimeout"}
    assert choose(review, row, last, candidate=HINT) is None
    assert choose(review, prior=row) is None


def test_mismatched_receipt_never_dispatched(review: Any) -> None:
    for changed in ({"url": WWW + "robots.txt"}, {"status": 302}):
        with pytest.raises(ValueError, match="disagree"):
            choose(review, receipt={**RECEIPT, **changed})
    with pytest.raises(ValueError, match="unreviewed address"):
        choose(
            review,
            {**REDIRECT, "host": "unrelated.org"},
            {**RECEIPT, "url": "https://unrelated.org/robots.txt"},
        )


def test_wait_ten_minutes_only_with_a_two_request_budget(review: Any) -> None:
    row = page("DomainDeferred", None)
    last = {**RECEIPT, "url": ROOT, "status": None, "error": "DomainDeferred"}
    for delay in (None, "0", "601", "600.1"):
        assert choose(review, {**row, "default_delay": delay}, last) is None
    job = choose(review, {**row, "default_delay": "600"}, last)
    assert job["stage"] == "respect_delay" and job["max_hops"] == 0
    config = job["config"]
    assert config.request_budget == 2
    assert config.domain_timeout_seconds > config.max_politeness_wait_seconds >= 600
    assert config.transient_retry_limit == config.max_redirects == 0


@pytest.mark.parametrize("reason", ["ConnectTimeout", "ReadTimeout", "RemoteProtocolError"])
def test_transient_once_only(review: Any, reason: str) -> None:
    row = {**REDIRECT, "rules": reason, "status": [None]}
    receipt = {**RECEIPT, "status": None, "error": reason}
    job = choose(review, row, receipt)
    assert job["stage"] == "timeout_or_protocol" and job["entry"] == ROOT
    assert job["config"].timeout_seconds == 18 and job["config"].transient_retry_limit == 0
    assert choose(review, row, receipt, recent=True) is None


def test_address_recheck_cannot_bypass_a_safety_stop(review: Any) -> None:
    row = {**REDIRECT, "rules": "URLSafetyError", "status": [None]}
    receipt = {**RECEIPT, "status": None, "error": "URLSafetyError"}
    for code in (None, "NonPublicAddress", "opt_out"):
        assert choose(review, row, receipt, candidate=HINT, dns=code) is None
    assert choose(review, row, receipt, candidate=HINT, dns="DNSTimeout")["entry"] == ROOT
    assert choose(review, row, receipt, candidate=HINT, dns="DNSNoAddress")["entry"] == WWW


def test_documented_address_is_an_untried_same_site_root(review: Any) -> None:
    job = choose(review, candidate=HINT)
    assert (job["entry"], job["stage"], job["sources"]) == (WWW, "documented_root", HINT["sources"])
    assert choose(review, candidate=HINT, recent=True) is None
    for url in ("https://elsewhere.org/", WWW + "?session=secret", "http://www.example.org/"):
        assert choose(review, candidate={**HINT, "url": url})["entry"] == ROOT
    assert (
        choose(review, candidate=HINT, prior={**REDIRECT, "host": "www.example.org"})["entry"]
        == ROOT
    )


def test_cap_increases_only_on_a_truncated_html_page(review: Any) -> None:
    row = page("truncated", 200)
    last = {
        **RECEIPT,
        "url": ROOT,
        "status": 200,
        "error": None,
        "truncated": True,
        "headers": {"content-type": "text/html; charset=utf-8"},
    }
    job = choose(review, row, last)
    assert job["stage"] == "large_page" and job["config"].max_response_bytes == 6_000_000
    for changed in ({"headers": {"content-type": "image/png"}}, {"truncated": False}):
        assert choose(review, row, {**last, **changed}) is None
    rules = {**REDIRECT, "rules": "truncated", "status": [200]}
    assert choose(review, rules, {**last, "url": ROOT + "robots.txt"}) is None


def test_redirect_requires_an_unresolved_uncontested_response(review: Any) -> None:
    assert choose(review)["stage"] == "rules_redirect"
    home = {**page("redirect", 301), "landing": "/en/"}
    job = choose(review, home, {**RECEIPT, "url": ROOT + "en/"})
    assert job["stage"] == "page_redirect" and job["entry"] == ROOT + "en/"
    for changed in (
        {"headers": {"cf-mitigated": "challenge"}},
        {"headers": {"cf-mitigated": "challenge, other"}},
        {"error": "ReadTimeout"},
        {"truncated": True},
        {"redirect_stop": "query_or_fragment"},
        {"redirect_stop": "different_site"},
        {"redirect_stop": "account_path"},
    ):
        assert choose(review, receipt={**RECEIPT, **changed}, candidate=HINT) is None
    blocked = {**REDIRECT, "status": [202]}
    challenge = {**RECEIPT, "status": 202, "headers": {"x-amzn-waf-action": "challenge"}}
    assert choose(review, blocked, challenge, candidate=HINT) is None
    assert choose(review, recent=True) is None
    assert choose(review, {**REDIRECT, "status": [304]}, {**RECEIPT, "status": 304}) is None
