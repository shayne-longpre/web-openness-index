"""Drive the pilot through the real probes with offline responses and a simulated clock."""

import asyncio
import gzip
import json
import sys
from collections.abc import Callable
from dataclasses import replace
from importlib import import_module
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import pytest

from web_openness.domains import registrable_domain
from web_openness.reader_access import choose_work

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
pilot = import_module("scripts.static_pilot")
HOST = "news.example.org"
ROOT = f"https://{HOST}/"
RULES = ROOT + "robots.txt"
WORK = ROOT + "articles/1"
LINK = '<a href="/articles/1">Headline</a>'
ALLOW = "User-agent: *\nAllow: /"


@pytest.fixture(autouse=True)
def isolate(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    cease = tmp_path / "cease.txt"
    cease.touch()
    monkeypatch.setattr(pilot, "CEASE", cease)
    monkeypatch.setattr(pilot, "OUT", tmp_path)
    monkeypatch.setattr(pilot, "CONFIG", replace(pilot.CONFIG, politeness_db_path=None))


def test_only_the_reviewed_independent_hosts(monkeypatch: pytest.MonkeyPatch) -> None:
    hosts = pilot.frame()
    assert hosts == pilot.frame() and hosts[:5] == list(pilot.CANARY)
    assert len(hosts) == len({registrable_domain(h) for h in hosts}) == 250
    monkeypatch.setattr(pilot, "FRAME", pilot.CEASE)
    with pytest.raises(ValueError, match="changed frame"):
        pilot.frame()


async def visit(
    monkeypatch: pytest.MonkeyPatch,
    *responses: httpx.Response | httpx.TransportError,
    choose: Callable[[str, str], str | None] = choose_work,
) -> dict[str, Any]:
    """Any retry, redirect, extra probe or wrong request order fails at dispatch."""
    monkeypatch.setattr(pilot, "CONFIG", replace(pilot.CONFIG, request_delay_seconds=0))
    calls: list[httpx.URL] = []

    def handle(request: httpx.Request) -> httpx.Response:
        assert request.method == "GET" and request.headers["user-agent"] == pilot.CONFIG.user_agent
        assert not {"authorization", "cookie", "proxy-authorization"} & request.headers.keys()
        assert str(request.url) == (RULES, ROOT, WORK)[len(calls)]
        response = responses[len(calls)]
        calls.append(request.url)
        if isinstance(response, httpx.TransportError):
            raise response
        return response

    row = {"host": HOST, "end": "rules", "requests": []}
    result: dict[str, Any] = await pilot.visit(HOST, httpx.MockTransport(handle), choose, row)
    assert len(calls) == len(responses) <= 3
    return result


async def test_at_most_one_story_and_no_private_headers(monkeypatch: pytest.MonkeyPatch) -> None:
    assert pilot.CONFIG.request_budget == 3
    assert pilot.CONFIG.transient_retry_limit == pilot.CONFIG.max_redirects == 0
    private = {"set-cookie": "id=private; Path=/", "www-authenticate": "Basic realm=private"}
    row = await visit(
        monkeypatch,
        httpx.Response(200, text=ALLOW, headers=private),
        httpx.Response(200, html=LINK + LINK.replace("/1", "/2"), headers=private),
        httpx.Response(200, html=LINK.replace("/1", "/3")),
    )
    assert row["end"] == "work" and len(row["requests"]) == 3
    assert row["requests"][1]["cookie_names"] == ("id",)
    assert "private" not in json.dumps(row)


@pytest.mark.parametrize("step", [0, 1, 2])
@pytest.mark.parametrize("status", [302, 403, 429, 503, None])
async def test_failure_ends_visit_without_retry_or_redirect(
    monkeypatch: pytest.MonkeyPatch, step: int, status: int | None
) -> None:
    before = [httpx.Response(200, text=ALLOW), httpx.Response(200, html=LINK)]
    failure = (
        httpx.ReadTimeout("secret detail")
        if status is None
        else httpx.Response(status, html=LINK, headers={"location": "/other", "retry-after": "0"})
    )
    row = await visit(monkeypatch, *before[:step], failure)
    assert len(row["requests"]) == step + 1
    assert row["requests"][-1]["status"] == status
    if status is None:
        assert row["requests"][-1]["error"] == "ReadTimeout"
        assert "secret detail" not in json.dumps(row)


@pytest.mark.parametrize(
    "phase",
    ["connection.start_tls", "http2.receive_response_headers", "http11.receive_response_body"],
)
async def test_transport_phase_without_private_error_details(phase: str) -> None:
    async def fail(request: httpx.Request) -> httpx.Response:
        trace = request.extensions["trace"]
        await trace("private.value.failed", {})
        await trace(phase + ".failed", {"exception": "private messages"})
        raise httpx.RemoteProtocolError("private exception")

    row = await pilot.visit(HOST, httpx.MockTransport(fail), None, {"host": HOST, "requests": []})
    assert row["requests"][0]["failure_phase"] == phase
    assert "private" not in json.dumps(row)


async def test_opt_out_before_and_between_requests(monkeypatch: pytest.MonkeyPatch) -> None:
    pilot.CEASE.write_text("example.org\n")
    assert (await visit(monkeypatch))["end"] == "opt_out"
    pilot.CEASE.write_text("")

    def opt_out(html: str, url: str) -> str:
        pilot.CEASE.write_text(HOST)
        return WORK

    row = await visit(
        monkeypatch, httpx.Response(200, text=ALLOW), httpx.Response(200, html=LINK), choose=opt_out
    )
    assert row["requests"][-1]["error"] == "RequestPolicyDenied"


async def test_deny_unknown_or_unaffordable_rules(monkeypatch: pytest.MonkeyPatch) -> None:
    for rules, end in (
        ("User-agent: *\nDisallow: /", "excluded"),
        ("<html>Not a policy</html>", "rules_unknown"),
    ):
        row = await visit(monkeypatch, httpx.Response(200, text=rules))
        assert row["end"] == end
    row = await visit(monkeypatch, httpx.Response(200, text=ALLOW + "\nCrawl-delay: 90"))
    assert row["requests"][-1]["error"] == "DomainDeferred"


@pytest.mark.parametrize(
    ("rules", "html", "headers"),
    [
        (ALLOW + "\nDisallow: /articles/", LINK, {}),
        (ALLOW, LINK, {"x-robots-tag": "index, NOFOLLOW"}),
        (ALLOW, LINK, {"x-robots-tag": "none"}),
        (ALLOW, LINK, {"cf-mitigated": "challenge"}),
        (ALLOW, LINK + '<meta name="robots" content="none">', {}),
        (ALLOW, LINK.replace("href", 'rel="nofollow" href'), {}),
        (ALLOW, LINK + " " * 300, {}),
    ],
)
async def test_no_work_after_opt_out_challenge_or_clipping(
    monkeypatch: pytest.MonkeyPatch, rules: str, html: str, headers: dict[str, str]
) -> None:
    monkeypatch.setattr(pilot, "CONFIG", replace(pilot.CONFIG, max_response_bytes=256))
    await visit(
        monkeypatch,
        httpx.Response(200, text=rules),
        httpx.Response(200, html=html, headers=headers),
    )


@pytest.mark.parametrize(
    "url",
    [
        ROOT,
        RULES,
        WORK + "?id=1",
        WORK + "#here",
        "https://other.example.org/articles/1",
        WORK.replace("https:", "http:"),
    ],
)
async def test_runner_rechecks_selector_output(monkeypatch: pytest.MonkeyPatch, url: str) -> None:
    row = await visit(
        monkeypatch,
        httpx.Response(200, text=ALLOW),
        httpx.Response(200, html=LINK),
        choose=lambda *_: url,
    )
    assert row["end"] == "work_skipped"


async def test_dispatch_clock_and_global_rate_limit_stop(monkeypatch: pytest.MonkeyPatch) -> None:
    now = 0.0
    sent: list[float] = []

    async def advance(delay: float) -> None:
        nonlocal now
        now += delay

    async def send(transport: object, request: httpx.Request) -> httpx.Response:
        sent.append(now)
        return httpx.Response(200 if len(sent) <= 2 else 429)

    monkeypatch.setattr(pilot, "time", SimpleNamespace(monotonic=lambda: now))
    monkeypatch.setattr(pilot, "asyncio", SimpleNamespace(sleep=advance, Lock=asyncio.Lock))
    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", send)
    pace = pilot.Pace()
    first, other = httpx.Request("GET", ROOT), httpx.Request("GET", "https://example.net/")
    async with pilot.PacedTransport(pace) as a, pilot.PacedTransport(pace) as b:
        for request in (
            httpx.Request("POST", ROOT),
            httpx.Request("GET", ROOT, headers={"cookie": "id=private"}),
            httpx.Request("GET", ROOT, headers={"authorization": "Bearer test"}),
            httpx.Request("GET", "http://example.org/"),
        ):
            with pytest.raises(RuntimeError, match="anonymous HTTPS GET"):
                await a.handle_async_request(request)
        await a.handle_async_request(first)
        await b.handle_async_request(other)
        await a.handle_async_request(first)
        await b.handle_async_request(other)
        with pytest.raises(pilot.PilotStopped):
            await a.handle_async_request(first)
    assert sent == [0, 2.5, 10, 70]
    assert pace.limits == 2


async def test_stop_file_blocks_even_a_waiting_dispatch() -> None:
    pace = pilot.Pace()
    (pilot.OUT / "STOP").touch()
    with pytest.raises(pilot.PilotStopped):
        await pace.wait()


@pytest.mark.parametrize("stop", [TimeoutError, pilot.PilotStopped])
async def test_partial_receipt_is_saved_and_never_replayed(
    monkeypatch: pytest.MonkeyPatch, stop: type[Exception]
) -> None:
    calls: list[str] = []

    class Interrupted(httpx.MockTransport):
        def __init__(self, pace: object) -> None:
            super().__init__(self.handle)
            self.dispatch = calls

        def handle(self, request: httpx.Request) -> httpx.Response:
            calls.append(str(request.url))
            if len(calls) == 1:
                return httpx.Response(200, text=ALLOW)
            raise stop

    monkeypatch.setattr(pilot, "CONFIG", replace(pilot.CONFIG, request_delay_seconds=0))
    monkeypatch.setattr(pilot, "frame", lambda: [HOST])
    monkeypatch.setattr(pilot, "PacedTransport", Interrupted)
    await pilot.main(5)
    await pilot.main(5)
    assert calls == [RULES, ROOT]
    row = json.loads(gzip.decompress((pilot.OUT / (HOST + ".json.gz")).read_bytes()))
    assert row["end"] == "interrupted" and row["dispatch"] == calls
    assert [item["url"] for item in row["requests"]] == [RULES]
