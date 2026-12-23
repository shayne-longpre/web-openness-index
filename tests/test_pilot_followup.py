"""Controlled responses exercise the same selection, robots, HTTP and replay paths as the pilot."""

import hashlib
from collections import Counter, defaultdict
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from importlib import import_module
from pathlib import Path
from types import ModuleType
from typing import Any
from unittest.mock import AsyncMock

import httpx
import pytest

from web_openness.config import ScanConfig
from web_openness.models import Confidence
from web_openness.probes.base import observation

HOST = "www.example.org"
HOME = "https://www.example.org/"
WORK = HOME + "article/a-story"
API = HOME + "openapi.json"
RULES = HOME + "robots.txt"
ALLOW = "User-agent: *\nAllow: /"
HTML = '<a rel="bookmark" href="/article/a-story">Story</a><a href="/openapi.json">API</a>'


@pytest.fixture
def pilot(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1]))
    module = import_module("scripts.pilot_followup")
    monkeypatch.setattr(module, "OUT", tmp_path / "followup")
    monkeypatch.setattr(module.crux, "OUT", tmp_path)
    monkeypatch.setattr(module.runner, "paused", lambda: False)
    cease = tmp_path / "cease"
    cease.touch()
    monkeypatch.setattr(module.runner.pilot, "CEASE", cease)
    return module


def receipt(url: str, text: str, age: int = 0) -> dict[str, object]:
    return dict(
        url=url,
        text=text,
        status=200,
        error=None,
        truncated=False,
        headers={"content-type": "text/plain" if url == RULES else "text/html"},
        at=(datetime.now(UTC) - timedelta(hours=age)).isoformat(),
        sha256=hashlib.sha256(text.encode()).hexdigest(),
        cookie_names=[],
        robots_tags=[],
    )


async def select(
    pilot: ModuleType, *, html: str = HTML, policy: str = ALLOW, age: int = 0, version: int = 1
) -> dict[str, Any]:
    rules = receipt(RULES, policy, age)
    client = pilot.SavedVisit([rules, receipt(HOME, html)])
    ctx = pilot.ProbeContext(HOST, HOME[:-1], pilot.CONFIG, client)
    await pilot.RobotsProbe().collect(ctx)
    await pilot.HomepageProbe().collect(ctx)
    await pilot.MetadataProbe().collect(ctx)
    return {**pilot.candidates(ctx, version=version), "policy": rules}


def config(pilot: ModuleType) -> ScanConfig:
    default: ScanConfig = pilot.CONFIG
    return replace(default, request_delay_seconds=0, politeness_db_path=None)


async def send(
    pilot: ModuleType, job: dict[str, Any], *responses: httpx.Response
) -> tuple[list[str], dict[str, Any]]:
    calls: list[str] = []

    def reply(request: httpx.Request) -> httpx.Response:
        assert request.method == "GET"
        assert not {"cookie", "authorization"}.intersection(request.headers)
        calls.append(str(request.url))
        return responses[len(calls) - 1]

    row: dict[str, Any] = dict(host=HOST, rules=None, work=None, api={})
    row["end"] = await pilot._http(row, job, httpx.MockTransport(reply), config=config(pilot))
    return calls, row


async def test_work_benchmark_keeps_old_evidence_with_the_old_address(pilot: ModuleType) -> None:
    sampling = import_module("scripts.pilot_work_sample")
    # The stronger newly recognized card is disallowed. Never substitute another
    # URL after the draw, or attach the old article's prose label to this one.
    rules = receipt(RULES, "User-agent: *\nDisallow: /42")
    page = receipt(
        HOME,
        '<a href="/article/a-story">Before</a><article><a href="/42"><h2>New</h2></a></article>',
    )
    prior = receipt(WORK, "Original")
    record = dict(
        host=HOST,
        html_sha256=page["sha256"],
        work=dict(
            html_sha256=prior["sha256"],
            at=prior["at"],
            cells={"human.article_evidence": {"value": {"prose": "short"}}},
        ),
    )
    visit = dict(host=HOST, requests=[rules, page])
    counts: defaultdict[str, Counter[str]] = defaultdict(Counter)
    await sampling.compare(visit, record, prior, counts)
    assert counts["v1"]["allowed_by_saved_rules"] == 1
    assert counts["v2"]["selected"] == 1 and counts["v2"]["allowed_by_saved_rules"] == 0
    assert counts["draws"] == {"changed": 1}
    assert counts["prior_prose_changed"] == {"short": 1}
    with pytest.raises(ValueError, match="selected work"):
        await sampling.compare(visit, record, dict(prior, url=HOME + "42"), counts)
    with pytest.raises(ValueError, match="landing"):
        await sampling.compare(visit, dict(record, html_sha256="wrong"), prior, counts)


async def test_typed_product_draw_never_replaces_a_disallowed_choice(pilot: ModuleType) -> None:
    html = '<a href="/products/blue">Blue</a><a href="/products/red">Red</a>'
    job = await select(pilot, html=html, version=3)
    assert job["kind"] == "product" and job["eligible"] == 2
    calls, _ = await send(pilot, job, httpx.Response(200, text="Details"))
    assert calls == [job["work"]]
    policy = "User-agent: *\nDisallow: " + job["work"].removeprefix(HOME[:-1])
    denied = await select(pilot, html=html, version=3, policy=policy)
    assert denied["work"] == job["work"] and not denied["permitted"]
    calls, _ = await send(pilot, denied)
    assert not calls


async def test_cached_rules_work_spec_no_operations_and_no_cookies(pilot: ModuleType) -> None:
    job = await select(pilot)
    assert job["work"] == WORK and job["permitted"] and job["api"] == API
    description = {
        "openapi": "3.1.0",
        "info": {"title": "Example", "version": "1"},
        "paths": {"/execute": {"post": {"security": [{"token": []}]}}},
    }
    calls, row = await send(
        pilot,
        job,
        httpx.Response(200, html="<p>Text</p>", headers={"Set-Cookie": "test=private"}),
        httpx.Response(200, json=description),
    )
    assert calls == [WORK, API]
    assert row["rules"] is None and row["end"] == "complete"
    assert row["work"]["cookie_names"] == ("test",) and "private" not in str(row)
    assert (
        row["api"]["agent.api_operations"]["value"]["post_put_patch_delete"]["scheme_required"] == 1
    )
    assert (await pilot.SavedVisit([row["work"]]).get(WORK)).text == "<p>Text</p>"


@pytest.mark.parametrize(
    "prefix",
    [
        '<meta name="robots" content="nofollow">',
        "<title>Client Challenge</title>",
        "<title>Just a moment...</title>",
    ],
)
async def test_no_work_or_api_on_unclear_pages(pilot: ModuleType, prefix: str) -> None:
    job = await select(pilot, html=prefix + HTML)
    assert job["work"] is job["api"] is None


async def test_selected_exclusion_is_evidence_not_a_visit(pilot: ModuleType) -> None:
    job = await select(pilot, policy="User-agent: *\nDisallow: /article\nDisallow: /openapi")
    assert job["work"] == WORK and not job["permitted"] and job["api"] is None
    calls, row = await send(pilot, job)
    assert calls == [] and row["end"] == "excluded"


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(403),
        httpx.Response(302, headers={"Location": "https://other.org/"}),
        httpx.Response(429),
        httpx.Response(200, html="<title>Client Challenge</title>"),
        httpx.Response(200, html="ok", headers={"cf-mitigated": "challenge"}),
    ],
)
async def test_bail_on_refusal_redirect_challenge_or_rate_limit(
    pilot: ModuleType, response: httpx.Response
) -> None:
    calls, row = await send(pilot, await select(pilot), response)
    assert calls == [WORK] and row["end"] == "work_stopped"


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(200, text="User-agent: *\nDisallow: /"),
        httpx.Response(403),
        httpx.Response(200, text="<html>Something went wrong</html>"),
    ],
)
async def test_refresh_stale_policy_cannot_continue_after_refusal(
    pilot: ModuleType, response: httpx.Response
) -> None:
    job = await select(pilot, age=25)
    calls, row = await send(pilot, job, response)
    assert calls == [RULES] and row["rules"]["status"] == response.status_code
    assert row["work"] is None and row["api"] == {}
    async with pilot.allowed_client(
        row,
        job,
        httpx.MockTransport(lambda _: pytest.fail("unexpected request")),
        {WORK},
        config=config(pilot),
        refresh_stale=False,
    ) as ctx:
        assert ctx is None


async def test_revalidate_scope_and_opt_out_immediately_before_request(pilot: ModuleType) -> None:
    job = await select(pilot)
    for url in ("http://www.example.org/x", HOME, RULES, "https://example.org/x", WORK + "?id=1"):
        calls, _ = await send(pilot, {**job, "work": url, "api": None})
        assert not calls
    pilot.runner.pilot.CEASE.write_text("example.org\n")
    calls, _ = await send(pilot, job)
    assert not calls
    pilot.runner.pilot.CEASE.write_text("")
    (pilot.crux.OUT / "STOP").touch()
    calls, _ = await send(pilot, job)
    assert not calls


async def test_resume_keeps_claims_even_on_interrupt_and_dns_only_makes_no_http(
    pilot: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    jobs = {h: dict(host=h, permitted=False, api=None, work=None) for h in ("a.org", "b.org")}
    monkeypatch.setattr(pilot.crux, "plan", lambda: (None, jobs))
    monkeypatch.setattr(pilot, "plan", AsyncMock(return_value=jobs))
    dns = AsyncMock(
        return_value={
            "agent.tollbit_gateway": observation(
                None, confidence=Confidence.NO_EVIDENCE, score=0, method="No matching gateway DNS"
            )
        }
    )
    monkeypatch.setattr(pilot.DNSMetadataProbe, "collect", dns)
    monkeypatch.setattr(
        pilot.runner.first_wave,
        "WaveTransport",
        lambda _: pytest.fail("DNS-only should not create an HTTP transport"),
    )
    await pilot.collect(0)
    dns.assert_not_called()
    pilot.OUT.mkdir()
    (pilot.OUT / "a.org.json.gz").touch()
    await pilot.collect(5)
    await pilot.collect(5)
    dns.assert_awaited_once()
    assert dns.await_args is not None
    assert dns.await_args[0][0].domain == "b.org"
    results = pilot.load_results()
    assert results["a.org"]["end"] == "interrupted"
    assert results["b.org"]["dns"]["outcome"] == "no_evidence"
    with pytest.raises(SystemExit, match="canaries"):
        await pilot.collect(25)


async def test_stale_rules_preserve_the_selected_target_and_its_new_block(
    pilot: ModuleType,
) -> None:
    job = await select(pilot, age=27)
    calls, row = await send(
        pilot,
        job,
        httpx.Response(200, text="User-agent: *\nDisallow: /article"),
        httpx.Response(404),
    )
    assert calls == [RULES, API]
    assert row["work"] is None
    assert row["api"]["agent.openapi"]["outcome"] == "no_evidence"


async def test_reject_cross_origin_or_tampered_saved_policy(pilot: ModuleType) -> None:
    job = await select(pilot)
    with pytest.raises(ValueError, match="invalid policy receipt"):
        await send(pilot, {**job, "host": "bad.example.org"})
    job["policy"]["text"] = "User-agent: *\nDisallow: /"
    with pytest.raises(ValueError, match="body cannot be verified"):
        await send(pilot, job)
