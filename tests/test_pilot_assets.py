"""Mocked HTTP through the production request gate. Never uses public DNS or a website."""

import base64
import hashlib
import json
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from importlib import import_module
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Self, TypedDict

import httpx
import pytest

HOST = "www.example.org"
HOME = f"https://{HOST}/"
SCRIPT, STYLE = HOME + "app.js", HOME + "app.css"


class Receipt(TypedDict):
    host: str
    status: list[int | None]
    rules: None
    cache: dict[str, dict[str, str]]
    end: str


@pytest.fixture
def pilot(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> ModuleType:
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1]))
    module = import_module("scripts.pilot_assets")
    follow = module.follow
    monkeypatch.setattr(follow, "OUT", tmp_path / "followup")
    monkeypatch.setattr(follow.crux, "OUT", tmp_path)
    monkeypatch.setattr(follow.runner, "paused", lambda: False)
    cease = tmp_path / "cease"
    cease.touch()
    monkeypatch.setattr(follow.runner.pilot, "CEASE", cease)
    return module


def test_priority_summary_needs_the_right_panel_and_denominators(
    pilot: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fidelity = import_module("scripts.pilot_fidelity")
    path = tmp_path / "comparison.json"
    monkeypatch.setattr(fidelity, "PRIORITY", path)
    assert fidelity.markdown(fidelity.load_priority()) == ""
    counts = dict(
        attempted=20, paired=19, comparable=18, equal_text=17, equal_gates=19, supported=18
    )
    for mode in ("fifo", "critical"):
        for stat in ("registered", "slots", "served", "complete"):
            counts[mode + "_" + stat] = 1
    data = dict(version=1, cohort_sha256=fidelity.reference.COHORT, counts=counts)
    path.write_text(json.dumps(data))
    assert "17/18 nonblank" in fidelity.markdown(fidelity.load_priority())
    for change in (dict(equal_text=19), dict(critical_slots=115), dict(fifo_registered=19)):
        with pytest.raises(ValueError, match="asset comparison"):
            fidelity.markdown(dict(data, counts=counts | change))
    with pytest.raises(ValueError, match="asset comparison"):
        fidelity.markdown(dict(data, cohort_sha256="stale"))


def test_only_source_declared_and_browser_requested_assets(pilot: ModuleType) -> None:
    page = SimpleNamespace(
        requested_url=HOME,
        robots_tags=(),
        text=(
            '<link rel="stylesheet" href="app.css"><script src="app.js"></script>'
            '<script src="/missing.js"></script><script src="https://other.org/a.js"></script>'
        ),
    )
    observed = [STYLE, SCRIPT, HOME + "dynamic.js", "https://other.org/a.js"]
    assert pilot.candidates(page, observed) == [SCRIPT, STYLE]
    assert pilot.candidates(page, [STYLE]) == []
    page.robots_tags = ("nofollow",)
    assert not pilot.candidates(page, observed)
    page.robots_tags = ()
    page.text += "<script src=/a.js></script><script src=/b.js></script>"
    assert not pilot.candidates(page, observed)


async def send(
    pilot: ModuleType,
    *responses: httpx.Response,
    age: int = 0,
    rules: str = "User-agent: *\nAllow: /",
    pin: str | None = None,
) -> tuple[Receipt, list[str]]:
    targets: list[str] = []

    def respond(request: httpx.Request) -> httpx.Response:
        assert request.method == "GET"
        assert not {"cookie", "authorization"}.intersection(request.headers)
        targets.append(str(request.url))
        return responses[len(targets) - 1]

    policy = dict(
        url=HOME + "robots.txt",
        text=rules,
        status=200,
        error=None,
        truncated=False,
        headers={"content-type": "text/plain"},
        cookie_names=[],
        robots_tags=[],
        at=(datetime.now(UTC) - timedelta(hours=age)).isoformat(),
        sha256=hashlib.sha256(rules.encode()).hexdigest(),
    )
    row = Receipt(host=HOST, status=[], rules=None, cache={}, end="pending")
    job = dict(host=HOST, policy=policy, home=HOME, urls=[SCRIPT, STYLE], pin=pin)
    cfg = replace(pilot.CONFIG, request_delay_seconds=0, politeness_db_path=None)
    row["end"] = await pilot.download(row, job, httpx.MockTransport(respond), config=cfg)
    return row, targets


async def test_reuse_verified_policy_no_page_reload(pilot: ModuleType) -> None:
    row, targets = await send(
        pilot,
        httpx.Response(
            200,
            headers={"content-type": "application/javascript", "set-cookie": "test=secret"},
            content=b"void 0;",
        ),
        httpx.Response(200, headers={"content-type": "text/css; charset=UTF-8"}, content=b"p{}"),
    )
    assert targets == [SCRIPT, STYLE]
    assert row["end"] == "complete" and row["status"] == [200, 200]
    assert row["cache"][STYLE]["sha256"] == hashlib.sha256(b"p{}").hexdigest()
    assert row["cache"][SCRIPT]["text"] == "void 0;" and "secret" not in str(row)


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(401),
        httpx.Response(403),
        httpx.Response(429),
        httpx.Response(302, headers={"location": "/next"}),
        httpx.Response(200, html="<p>try again</p>"),
        httpx.Response(200, headers={"content-type": "text/javascript"}, content=b"<html>"),
        httpx.Response(
            200,
            headers={"content-type": "text/javascript", "cf-mitigated": "challenge"},
            content=b"void 0;",
        ),
        httpx.Response(200, headers={"content-type": "text/javascript"}, content=b"\xff"),
        httpx.Response(200, headers={"content-type": "text/javascript"}, content=b"x" * 1_500_001),
    ],
)
async def test_no_redirect_retry_or_second_asset_after_problem(
    pilot: ModuleType,
    response: httpx.Response,
) -> None:
    row, targets = await send(pilot, response)
    assert targets == [SCRIPT]
    assert row["end"] == "asset_stopped" and row["cache"] == {}


async def test_exclusions_stale_rules_stop_and_opt_out(pilot: ModuleType) -> None:
    assert not (await send(pilot, age=24))[1]
    assert not (await send(pilot, rules="User-agent: *\nDisallow: /app.js"))[1]
    pilot.follow.runner.pilot.CEASE.write_text("example.org\n")
    assert not (await send(pilot))[1]
    pilot.follow.runner.pilot.CEASE.write_text("")
    (pilot.follow.crux.OUT / "STOP").touch()
    assert not (await send(pilot))[1]


async def test_reject_module_when_published_integrity_mismatches(pilot: ModuleType) -> None:
    row, targets = await send(
        pilot,
        httpx.Response(200, headers={"content-type": "application/javascript"}, content=b"void 0;"),
        pin="0" * 64,
    )
    assert targets == [SCRIPT] and not row["cache"] and row["end"] == "asset_stopped"


async def test_cross_origin_reuse_only_for_the_same_verified_bytes(
    pilot: ModuleType,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    source = "console.log(1)"
    digest = hashlib.sha256(source.encode())
    encoded = base64.b64encode(digest.digest()).decode()
    jobs = {}
    for name in (HOST, "www.example.net"):
        home = "https://" + name + "/"
        url = home + "cdn/webmcp-abc.js"
        escaped = url.removeprefix("https:").replace("/", r"\/")
        html = (
            "<script>if(document.modelContext.registerTool)"
            f'load("{escaped}", "sha256-{encoded}");</script>'
        )
        page = SimpleNamespace(requested_url=home, text=html)
        assert pilot.adapter(page, []) is None
        assert pilot.adapter(page, [url + "?q=1"]) is None
        assert pilot.adapter(page, [url]) == (url, digest.hexdigest())
        jobs[name] = dict(
            key=name,
            host=name,
            home=home,
            html=html,
            urls=[url],
            pin=digest.hexdigest(),
            allowed=name == HOST,
        )
    assert list(pilot.transfers(jobs)) == [HOST]
    item = dict(text=source, sha256=digest.hexdigest())
    results = {HOST: dict(key=HOST, end="complete", cache={HOME + "cdn/webmcp-abc.js": item})}

    class Replay:
        async def __aenter__(self) -> Self:
            return self

        async def __aexit__(self, *args: object) -> None:
            pass

        async def observe(
            self,
            home: str,
            html: str,
            *,
            assets: dict[str, str],
        ) -> dict[str, int]:
            assert assets == {home + "cdn/webmcp-abc.js": source}
            return {"cached_assets": 1}

    monkeypatch.setattr(pilot, "OUT", tmp_path)
    monkeypatch.setattr(pilot, "SavedBrowser", Replay)
    await pilot.replay(jobs, results)
    replay = tmp_path / "browser-assets"
    assert json.loads((replay / (HOST + ".json")).read_bytes())["asset_source"] == "same_origin"
    assert (
        json.loads((replay / "www.example.net.json").read_bytes())["asset_source"] == "shared_sri"
    )
    item["text"] = "different bytes"
    with pytest.raises(ValueError, match="integrity"):
        await pilot.replay(jobs, results)
