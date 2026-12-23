"""Preserve a single origin and capture for every offline pilot comparison."""

import gzip
import hashlib
import json
from importlib import import_module
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

HOST, WWW = "example.org", "www.example.org"
TARGET = {"host": HOST, "domain": HOST, "url": "https://example.org/", "review_status": "eligible"}


@pytest.fixture
def sources(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1]))
    module = import_module("scripts.pilot_sources")
    monkeypatch.setattr(module.crux_pilot, "OUT", tmp_path / "chrome")
    monkeypatch.setattr(module, "OUT", tmp_path / "indicators")
    monkeypatch.setattr(module, "PRIOR", ("older", "newer", "static-pilot-test"))
    return module


def save(directory: Path, payload: dict[str, Any], host: str = HOST) -> Path:
    directory.mkdir(exist_ok=True)
    path = directory / (host + ".json.gz")
    path.write_bytes(gzip.compress(json.dumps(payload).encode()))
    return path


def visit(host: str = HOST, *, day: int = 1, landing: str = "/") -> dict[str, Any]:
    at = f"2026-12-{day:02d}T00:00:00+00:00"
    return dict(
        host=host,
        requests=[
            dict(url=f"https://{host}/robots.txt", at=at),
            dict(url=f"https://{host}{landing}", at=at),
        ],
    )


def chrome(*visits: dict[str, Any]) -> dict[str, Any]:
    result = dict(host=HOST, stage="crux", entry=TARGET["url"], end="home")
    return dict(result=result, visits=visits)


def test_use_last_origin_and_its_own_rules_after_redirects(sources: ModuleType) -> None:
    final = visit(WWW, landing="/en/")
    final["requests"].insert(1, {"url": f"https://{WWW}/"})
    save(sources.crux_pilot.OUT, chrome(visit(), final))
    actual = sources.primary(TARGET)
    assert actual["host"] == WWW
    assert [r["url"] for r in actual["requests"]] == [
        f"https://{WWW}/robots.txt",
        f"https://{WWW}/en/",
    ]
    for status in ("archive_only", "screened_out", "opt_out", "prior_sample"):
        assert sources.primary({**TARGET, "review_status": status}) is None


@pytest.mark.parametrize(
    "change",
    [
        {"stage": "other"},
        {"entry": "https://example.org/elsewhere"},
        {"host": WWW},
    ],
)
def test_receipt_identity_must_match_roster(sources: ModuleType, change: dict[str, str]) -> None:
    payload = chrome(visit())
    payload["result"].update(change)
    save(sources.crux_pilot.OUT, payload)
    with pytest.raises(ValueError, match="unexpected Chrome visit"):
        sources.primary(TARGET)


@pytest.mark.parametrize(
    ("index", "url"),
    [
        (0, "https://www.example.org/robots.txt"),
        (1, "http://example.org/"),
        (1, "https://www.example.org/"),
        (1, "https://example.org/robots.txt"),
        (1, "https://example.org@elsewhere.org/"),
    ],
)
def test_cannot_join_rules_and_pages_from_different_origins(
    sources: ModuleType, index: int, url: str
) -> None:
    payload = visit()
    payload["requests"][index]["url"] = url
    save(sources.crux_pilot.OUT, chrome(payload))
    with pytest.raises(ValueError, match=r"same-origin|page origin"):
        sources.primary(TARGET)


def test_do_not_follow_receipt_links(sources: ModuleType, tmp_path: Path) -> None:
    assert sources.primary(TARGET) is None
    directory = sources.crux_pilot.OUT
    directory.mkdir()
    payload = save(tmp_path, chrome(visit()))
    (directory / payload.name).symlink_to(payload)
    with pytest.raises(ValueError, match="receipt link"):
        sources.primary(TARGET)


def test_empty_claim_is_not_a_completed_visit(sources: ModuleType) -> None:
    sources.crux_pilot.OUT.mkdir()
    (sources.crux_pilot.OUT / (HOST + ".json.gz")).touch()
    assert sources.primary(TARGET) is None


def test_unapproved_subdomain_is_not_a_landing_host(sources: ModuleType) -> None:
    save(sources.crux_pilot.OUT, chrome(visit("api.example.org")))
    with pytest.raises(ValueError, match="unreviewed landing"):
        sources.primary(TARGET)


def test_prior_sample_requires_exact_host_and_root_not_an_article(
    sources: ModuleType, tmp_path: Path
) -> None:
    target = {**TARGET, "review_status": "prior_sample"}
    old, new, other = visit(day=2), visit(day=4), visit(WWW, day=5)
    new["requests"].append({"url": "https://example.org/an-article"})
    save(tmp_path / "older", old)
    save(tmp_path / "newer", {"visits": [other, visit(day=6, landing="/en/")]})
    assert sources.prior_visits([target])[HOST]["source"] == "older"
    save(tmp_path / "static-pilot-test", new)
    best = sources.prior_visits([target])
    assert set(best) == {HOST}
    assert best[HOST]["requests"] == new["requests"][:2]
    assert sources.prior_visits([TARGET]) == {}


def test_never_fill_a_new_rules_only_visit_with_an_older_page(
    sources: ModuleType, tmp_path: Path
) -> None:
    latest = visit(day=5)
    latest["requests"].pop()
    save(tmp_path / "older", visit(day=3))
    save(tmp_path / "newer", latest)
    best = sources.prior_visits([{**TARGET, "review_status": "prior_sample"}])
    assert best[HOST]["requests"] == latest["requests"]


def test_verify_prior_alias_from_same_chain_only(sources: ModuleType, tmp_path: Path) -> None:
    target = {**TARGET, "review_status": "prior_sample"}
    start, end = visit(), visit(WWW, day=2)
    for record in start["requests"] + end["requests"]:
        record["status"] = 200
    start["requests"][1].update(
        status=301,
        error="TooManyRedirects",
        truncated=False,
        headers={},
        safe_redirect=f"https://{WWW}/",
    )
    result = dict(host=HOST, status=[200, 301, 200, 200])
    save(tmp_path / "older", dict(result=result, visits=[start, end]))
    recovered = sources.verified_aliases([target])[HOST]
    assert recovered["host"] == WWW and recovered["requests"] == end["requests"]
    assert recovered["redirected_from"] == TARGET["url"]
    assert sources.verified_aliases([TARGET]) == {}
    end["requests"][1]["url"] += "not-the-target"
    save(tmp_path / "older", dict(result=result, visits=[start, end]))
    with pytest.raises(ValueError, match="unverified prior alias"):
        sources.verified_aliases([target])
    save(tmp_path / "newer", visit(day=4))
    assert sources.verified_aliases([target]) == {}


def test_prefer_latest_instant_not_latest_local_clock(sources: ModuleType, tmp_path: Path) -> None:
    first, second = visit(), visit()
    first["requests"][0]["at"] = "2026-12-19T11:00:00+04:00"
    second["requests"][0]["at"] = "2026-12-19T10:00:00Z"
    save(tmp_path / "older", first)
    save(tmp_path / "newer", second)
    best = sources.prior_visits([{**TARGET, "review_status": "prior_sample"}])
    assert best[HOST]["source"] == "newer"


async def test_only_intact_complete_html_passes_replay(sources: ModuleType) -> None:
    text = "<article>Verified content.</article>"
    row: dict[str, Any] = dict(
        url=TARGET["url"],
        at="2026-12-19T03:45:00Z",
        status=200,
        text=text,
        sha256=hashlib.sha256(text.encode()).hexdigest(),
        truncated=False,
        error=None,
        headers={"content-type": "text/html"},
        robots_tags=[],
        cookie_names=[],
    )
    assert (await sources.saved_page(row)).text == text
    with pytest.raises(ValueError, match="cannot be verified"):
        await sources.saved_page({**row, "text": "changed"})
    for patch in (
        {"truncated": True},
        {"status": 403},
        {"headers": {**row["headers"], "cf-mitigated": "challenge"}},
    ):
        assert await sources.saved_page({**row, **patch}) is None


@pytest.mark.parametrize(
    ("html", "expected"),
    [
        ("<title>Client Challenge</title>", True),
        ("<TITLE>just   a MOMENT&hellip;</TITLE>", True),
        ("<title>403 Forbidden</title>", True),
        ("<title>Are you a robot?</title>", True),
        ("<title>Checking your browser...</title>", True),
        ("<title>Attention Required! | Cloudflare</title>", True),
        ("<title>Access denied? How to recover your account</title>", False),
        ("<title>News</title><p>Access denied</p>", False),
        ("<script>const title = '<title>Client Challenge</title>'</script>", False),
        ("<svg><title>Security check</title></svg><h1>News</h1>", False),
        ("<template><title>Access denied</title></template>", False),
        ("<!-- <title>403 Forbidden</title> -->", False),
    ],
)
def test_gate_uses_the_document_title_not_visible_words_or_script_literals(
    sources: ModuleType, html: str, expected: bool
) -> None:
    assert import_module("scripts.page_quality").is_interstitial(html) is expected
