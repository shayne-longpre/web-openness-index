"""Admission checks must fail before the first DNS or HTTP call."""

import gzip
import json
from dataclasses import replace
from datetime import UTC, datetime
from importlib import import_module
from pathlib import Path
from typing import Any

import httpx
import pytest


@pytest.fixture
def pilot(monkeypatch: pytest.MonkeyPatch) -> Any:
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1]))
    return import_module("scripts.crux_pilot")


def target(host: str, band: int = 1000) -> dict[str, Any]:
    return dict(
        host=host,
        domain=host.removeprefix("www."),
        url="https://" + host + "/",
        review_status="needs_review",
        hold_sources=[],
        tranco_overlap=False,
        stratum_upper=band,
    )


@pytest.mark.parametrize("with_sources", [False, True])
async def test_collect_write_report_and_resume(
    pilot: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, with_sources: bool
) -> None:
    runner = pilot.runner
    old, new = "old.org", "www.example.org"
    rows, jobs = pilot.reviewed([target(old), target(new)], [old + " eligible", new + " eligible"])
    if not with_sources:
        jobs[new].pop("sources")
    jobs[new]["config"] = replace(pilot.CONFIG, request_delay_seconds=0, politeness_db_path=None)
    calls = []
    original = runner.recover

    class Offline(httpx.MockTransport):
        def __init__(self, pace: object) -> None:
            super().__init__(self.reply)
            self.dispatch: list[str] = []

        def reply(self, request: httpx.Request) -> httpx.Response:
            self.dispatch.append(datetime.now(UTC).isoformat())
            calls.append(str(request.url))
            if request.url.path == "/robots.txt":
                return httpx.Response(200, text="User-agent: *\nAllow: /")
            return httpx.Response(200, html="<p>" + "source text " * 12 + "</p>")

    async def visit(*args: Any, **kwargs: Any) -> Any:
        return await original(*args, transport_factory=Offline, **kwargs)

    monkeypatch.setattr(runner, "recover", visit)
    monkeypatch.setattr(pilot, "plan", lambda: (rows, jobs))
    monkeypatch.setattr(pilot, "OUT", tmp_path)
    monkeypatch.setattr(pilot, "RETIRED", {old})
    monkeypatch.setattr(runner, "paused", lambda: False)
    with pytest.raises(ValueError, match="interrupted"):
        await pilot.run(5)
    (tmp_path / (old + ".json.gz")).touch()
    await pilot.run(5)
    await pilot.run(5)
    assert calls == ["https://www.example.org/robots.txt", "https://www.example.org/"]
    result = json.loads(gzip.decompress((tmp_path / (new + ".json.gz")).read_bytes()))["result"]
    assert result["sources"] == (["crux"] if with_sources else [])
    data = json.loads((tmp_path / "coverage.json").read_text())
    assert data["static_text"] == data["html"] == data["attempted"] == data["errors"] == 1
    assert data["recorded"] == 2


def test_order_and_screening(pilot: Any) -> None:
    targets = [target("www.a.org"), target("b.org"), target("c.org", 10000), target("d.org", 10000)]
    lines = ["www.a.org eligible", "b.org eligible", "c.org eligible", "d.org screened_out"]
    rows, jobs = pilot.reviewed(targets, lines)
    assert list(jobs) == ["www.a.org", "c.org", "b.org"]
    assert jobs["www.a.org"]["entry"] == "https://www.a.org/"
    assert rows[-1]["review_status"] == "screened_out"
    assert all(t["review_status"] == "needs_review" for t in targets)
    for invalid in (lines[:-1], lines[::-1], [*lines, lines[-1]]):
        with pytest.raises(ValueError):
            pilot.reviewed(targets, invalid)
    with pytest.raises(ValueError):
        pilot.reviewed(
            [target("a.org"), target("www.a.org")], ["a.org eligible", "www.a.org eligible"]
        )


@pytest.mark.parametrize(
    "patch",
    [
        {"review_status": "archive_only"},
        {"review_status": "opt_out"},
        {"hold_sources": ["community"]},
        {"tranco_overlap": True},
        {"url": "https://evil.org/"},
        {"domain": "foreign.org"},
        {"url": "https://example.org/account"},
    ],
)
def test_cannot_expand_scope(pilot: Any, patch: dict[str, Any]) -> None:
    with pytest.raises(ValueError):
        pilot.reviewed([{**target("example.org"), **patch}], ["example.org eligible"])


@pytest.mark.parametrize(("limit", "n"), [(25, 5), (1000, 25)])
def test_staged_gate_checks_real_results(pilot: Any, limit: int, n: int) -> None:
    jobs = dict.fromkeys(range(n + 1))
    rows = {i: dict(end="home", status=[200, 200]) for i in range(n)}
    pilot.checkpoints(jobs, rows, limit)
    for error in ({"end": "interrupted"}, {"status": [200, 429]}, {"end": "replay_error"}):
        broken = {**rows, n - 1: {**rows[n - 1], **error}}
        with pytest.raises(SystemExit):
            pilot.checkpoints(jobs, broken, limit)
    rows.pop(n - 1)
    with pytest.raises(SystemExit):
        pilot.checkpoints(jobs, rows, limit)
    with pytest.raises(SystemExit):
        pilot.checkpoints(jobs, {i: dict(end="rules_unknown", status=[None]) for i in jobs}, limit)
