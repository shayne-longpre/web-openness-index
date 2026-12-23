"""Exercise the collection and offline review on isolated HTTP responses."""

import gzip
import json
from dataclasses import replace
from importlib import import_module
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import pytest

HOST = "example.org"
ROOT = "https://example.org/"
SECRET = "private-marker"


@pytest.fixture
def review(monkeypatch: pytest.MonkeyPatch) -> Any:
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1]))
    return import_module("scripts.access_outcomes")


async def capture(directory: Path, *replies: httpx.Response) -> dict[str, Any]:
    pilot = import_module("scripts.static_pilot")
    pending = iter(replies)
    async with httpx.MockTransport(lambda _: next(pending)) as transport:
        row = await pilot.visit(
            HOST,
            transport,
            None,
            {"host": HOST, "requests": []},
            config=replace(pilot.CONFIG, request_delay_seconds=0, politeness_db_path=None),
        )
    assert len(row["requests"]) == len(replies)
    (directory / f"{HOST}.json.gz").write_bytes(gzip.compress(json.dumps(row).encode()))
    return dict(row)


def outcome(reason: str, step: str = "rules") -> dict[str, str]:
    return {"host": HOST, "last_host": HOST, "outcome": reason, "last_step": step}


@pytest.mark.parametrize(
    ("status", "headers", "expected", "provider"),
    [
        (403, {"cf-mitigated": "challenge"}, "challenge", "cloudflare"),
        (202, {"x-amzn-waf-action": "challenge"}, "challenge", "aws_waf"),
        (405, {"x-amzn-waf-action": "captcha"}, "captcha", "aws_waf"),
        (403, {"cf-mitigated": "challenge, other"}, "ambiguous_challenge", None),
        (
            202,
            {"cf-mitigated": "challenge", "x-amzn-waf-action": "challenge"},
            "ambiguous_challenge",
            None,
        ),
        (403, {"x-amzn-waf-action": "challenge", "cf-ray": SECRET}, "http_403", None),
    ],
)
async def test_challenge_requires_exact_header_and_status(
    tmp_path: Path,
    review: Any,
    status: int,
    headers: dict[str, str],
    expected: str,
    provider: str | None,
) -> None:
    await capture(tmp_path, httpx.Response(status, headers=headers, html=SECRET))
    label = "http_403" if expected == "http_403" else "challenge_or_ambiguous"
    rows = await review.review([outcome(label)], [tmp_path])
    assert rows[HOST]["finding"] == expected and rows[HOST].get("provider") == provider
    assert SECRET not in json.dumps(rows)
    if label == "http_403":
        assert rows[HOST]["edge_response_hints"] == ["cloudflare"]


async def test_page_refusal_never_inherits_a_rules_provider(tmp_path: Path, review: Any) -> None:
    await capture(tmp_path, httpx.Response(403, headers={"cf-mitigated": "challenge"}))
    latest = tmp_path / "recovery"
    latest.mkdir()
    visit = await capture(
        latest,
        httpx.Response(200, headers={"cf-ray": SECRET}, text="User-agent: *\nAllow: /"),
        httpx.Response(403),
    )
    saved = {"result": {"host": HOST}, "visits": [visit]}
    path = latest / f"{HOST}.json.gz"
    path.write_bytes(gzip.compress(json.dumps(saved).encode()))
    rows = await review.review([outcome("http_403", "page")], [tmp_path, latest])
    assert "edge_response_hints" not in rows[HOST]
    counts = review.summary(rows)
    assert counts["by_step"] == {"rules": {}, "page": {"http_403": 1}}
    assert counts["challenge_providers"] == {}
    with pytest.raises(ValueError, match="capture step"):
        await review.review([outcome("http_403")], [latest])


@pytest.mark.parametrize("named", [True, False])
async def test_robots_exclusions_rechecked_by_product(
    tmp_path: Path,
    review: Any,
    named: bool,
) -> None:
    token = review.CONFIG.user_agent_token if named else "*"
    text = f"User-agent: {token}\nDisallow: /"
    await capture(tmp_path, httpx.Response(200, text=text))
    details = await review.review([outcome("excluded")], [tmp_path])
    assert details[HOST]["finding"] == ("excluded_named" if named else "excluded_wildcard")
    assert details[HOST]["target"] == ROOT


async def test_replay_only_confirms_the_actual_denied_path(tmp_path: Path, review: Any) -> None:
    visit = await capture(
        tmp_path,
        httpx.Response(200, text="User-agent: *\nDisallow: /fr/"),
        httpx.Response(301, headers={"location": "/fr/"}),
    )
    path = tmp_path / f"{HOST}.json.gz"
    visit["end"] = "landing_excluded"
    row = outcome("landing_excluded", "page")
    for target in (None, ROOT + "fr/"):
        if target:
            visit["denied_url"] = target
        path.write_bytes(gzip.compress(json.dumps(visit).encode()))
        details = await review.review([row], [tmp_path])
        assert details[HOST]["target"] == ROOT + "fr/"
        assert details[HOST]["step"] == "rules"
    visit["denied_url"] = ROOT
    path.write_bytes(gzip.compress(json.dumps(visit).encode()))
    with pytest.raises(ValueError, match="outcome differs"):
        await review.review([row], [tmp_path])


@pytest.mark.parametrize(
    ("mime", "body", "expected"),
    [
        ("application/blank", "<html>Access Denied", "html_instead_of_rules"),
        ("application/json", '{"error": 1}', "json_instead_of_rules"),
        ("text/plain", "No policy here", "unrecognized_rules"),
    ],
)
async def test_invalid_rules_are_not_refusals(
    tmp_path: Path,
    review: Any,
    mime: str,
    body: str,
    expected: str,
) -> None:
    visit = await capture(tmp_path, httpx.Response(200, text=body, headers={"content-type": mime}))
    row = outcome("unrecognized")
    assert (await review.review([row], [tmp_path]))[HOST]["finding"] == expected
    visit["requests"][0]["text"] += "altered"
    (tmp_path / f"{HOST}.json.gz").write_bytes(gzip.compress(json.dumps(visit).encode()))
    with pytest.raises(ValueError, match="verified"):
        await review.review([row], [tmp_path])


def test_compare_gaps_preserves_denominators_and_restriction_stage(review: Any) -> None:
    before = [
        {"host": h, "kind": "site", "outcome": reason, "html": reason == "html"}
        for h, reason in zip(
            "abcde", ["redirect:unknown", "http_403", "http_403", "held", "html"], strict=True
        )
    ]
    after = [{**before[0], "outcome": "html", "html": True}, *before[1:]]
    details = {
        "b": {"finding": "http_403", "step": "rules"},
        "c": {"finding": "http_403", "step": "page"},
    }
    counts = review.compare_gaps(before, list(reversed(after)), details)
    assert counts["redirect_outcomes"] == {"html": 1}
    assert {r["now"]: r["count"] for r in counts["transitions"]} == {
        "Held offline": 1,
        "Complete page": 1,
        "Rules file restriction": 1,
        "Page restriction": 1,
    }
    with pytest.raises(ValueError, match="sample"):
        review.compare_gaps(before, after[:-1], details)
    with pytest.raises(ValueError, match="lost page"):
        review.compare_gaps(before, [*after[:-1], {**after[-1], "html": False}], details)


async def test_www_page_is_compared_to_sampled_label(tmp_path: Path, review: Any) -> None:
    html = (
        '<script type="application/ld+json">{"@context":"https://schema.org",'
        '"@type":"School","url":"https://www.example.org/"}</script>' + "word " * 20
    )
    visit = await capture(tmp_path, httpx.Response(404), httpx.Response(200, html=html))
    visit["host"] = "www.example.org"
    for receipt in visit["requests"]:
        receipt["url"] = receipt["url"].replace(HOST, visit["host"])
    data = {"result": {"host": HOST}, "visits": [visit]}
    (tmp_path / f"{HOST}.json.gz").write_bytes(gzip.compress(json.dumps(data).encode()))
    prior = SimpleNamespace(
        function="finance", topic="finance", hold=False, evidence="verified", kind="site"
    )
    row = {"host": HOST, "html": True, "last_host": visit["host"]}
    pages = await review.review_pages([row], [tmp_path], {HOST: prior})
    assert pages[HOST] == {
        "observed_host": "www.example.org",
        "quality": "static_text",
        "label_check": "conflict",
    }
    with pytest.raises(ValueError, match="inconsistent"):
        await review.review_pages([{**row, "last_host": HOST}], [tmp_path], {})
