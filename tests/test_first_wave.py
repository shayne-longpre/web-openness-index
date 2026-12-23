"""Offline safeguards for one rules request and at most one anonymous homepage."""

import gzip
import json
from functools import partial
from importlib import import_module
from pathlib import Path
from typing import Any

import httpcore
import httpx
import pytest


@pytest.fixture
def wave(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Any:
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1]))
    module = import_module("scripts.first_wave")
    monkeypatch.setattr(module, "OUT", tmp_path)
    return module


@pytest.mark.parametrize("override", [None, 18])
async def test_pinned_connection_preserves_identity(
    wave: Any, monkeypatch: pytest.MonkeyPatch, override: int | None
) -> None:
    async def resolver(url: httpx.URL, *, timeout: float) -> tuple[str]:
        assert timeout == (override or wave.CONFIG.timeout_seconds)
        assert url.host == "news.example.org"
        return ("192.0.2.10",)

    monkeypatch.setattr(wave, "validate_public_url", resolver)
    request = httpx.Request("GET", "https://news.example.org/robots.txt")
    if override:
        request.extensions["timeout"] = {"connect": override}
    async with wave.WaveTransport(wave.pilot.Pace()) as transport:
        outgoing = await transport.prepare(request)
    assert outgoing.url.host == "192.0.2.10"
    assert outgoing.headers["host"] == outgoing.extensions["sni_hostname"] == request.url.host
    assert outgoing.url.path == "/robots.txt"


async def test_pinned_siblings_do_not_reuse_tls_identity(
    wave: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    # A persistent connection could serve both requests. Only the network is fake:
    # use the actual connection pool and observe which TLS handshakes it starts.
    response = b"HTTP/1.1 200 OK\r\nContent-Length: 0\r\n\r\n"
    backend = httpcore.AsyncMockBackend([response, response])
    pool = partial(httpcore.AsyncConnectionPool, network_backend=backend)
    monkeypatch.setattr(httpcore, "AsyncConnectionPool", pool)
    handshakes: list[str] = []

    async def resolve(url: httpx.URL, *, timeout: float) -> tuple[str]:
        return ("192.0.2.10",)

    async def trace(event: str, data: dict[str, Any]) -> None:
        if event == "connection.start_tls.started":
            handshakes.append(data["server_hostname"])

    monkeypatch.setattr(wave, "validate_public_url", resolve)
    monkeypatch.setattr(wave.pilot, "CONFIG", wave.replace(wave.CONFIG, request_delay_seconds=0))
    transport = wave.WaveTransport(wave.pilot.Pace(wave.OUT, interval=0))
    hosts = ["www.example.org", "static.example.org"]
    async with httpx.AsyncClient(transport=transport) as client:
        for host in hosts:
            await client.get(f"https://{host}/robots.txt", extensions={"trace": trace})
    assert handshakes == hosts


async def test_only_home_replays_original_bytes(wave: Any) -> None:
    replay = import_module("scripts.replay_static_pilot")
    raw = "<title>café</title>".encode("latin1")
    calls = []

    def reply(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        if request.url.path == "/robots.txt":
            return httpx.Response(200, text="User-agent: *\nAllow: /")
        return httpx.Response(
            200, content=raw, headers={"content-type": "text/html; charset=iso-8859-1"}
        )

    config = wave.replace(wave.CONFIG, request_delay_seconds=0, politeness_db_path=None)
    visit = await wave.pilot.visit(
        "example.org",
        httpx.MockTransport(reply),
        None,
        {"host": "example.org", "requests": []},
        config=config,
    )
    assert calls == ["/robots.txt", "/"] and config.request_budget == 2
    page = await replay.SavedVisit(visit["requests"][1:]).get("https://example.org/")
    assert page.body == raw and page.text == "<title>café</title>"


async def test_held_host_stop_and_resume(wave: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(wave, "frame", lambda: (["a.example", "b.example"], {"a.example"}))
    (wave.OUT / "STOP").touch()
    with pytest.raises(SystemExit):
        await wave.run(2)
    assert not list(wave.OUT.glob("*.gz"))
    (wave.OUT / "STOP").unlink()
    partial = wave.OUT / "b.example.json.gz"
    partial.touch()
    await wave.run(2)
    assert not partial.read_bytes()
    assert json.loads(gzip.decompress((wave.OUT / "a.example.json.gz").read_bytes())) == {
        "host": "a.example",
        "end": "held_archive_only",
        "requests": [],
        "dispatch": [],
    }


async def test_pace_starts_after_a_slow_opt_out_check(
    wave: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    import asyncio
    from types import SimpleNamespace

    now = 0.0
    starts: list[float] = []

    async def advance(delay: float) -> None:
        nonlocal now
        now += delay

    def check(path: Path) -> Any:
        nonlocal now
        if not starts:
            now += 0.12
        return SimpleNamespace(blocks=lambda host: False)

    async def send(transport: object, request: httpx.Request) -> httpx.Response:
        starts.append(now)
        return httpx.Response(200)

    pilot = wave.pilot
    monkeypatch.setattr(pilot, "time", SimpleNamespace(monotonic=lambda: now))
    monkeypatch.setattr(pilot, "asyncio", SimpleNamespace(sleep=advance, Lock=asyncio.Lock))
    monkeypatch.setattr(pilot, "CeaseList", SimpleNamespace(load=check))
    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", send)
    pace = pilot.Pace(wave.OUT, interval=2.75)
    async with pilot.PacedTransport(pace) as a, pilot.PacedTransport(pace) as b:
        await a.handle_async_request(
            httpx.Request("GET", "https://a.example/", extensions={"woi_interval": 600})
        )
        await b.handle_async_request(httpx.Request("GET", "https://b.example/"))
        await a.handle_async_request(httpx.Request("GET", "https://a.example/en/"))
    assert starts == pytest.approx([0.12, 2.87, 600.12])
