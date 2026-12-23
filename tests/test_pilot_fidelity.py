"""No independent layout or login evidence from unmatched browser inputs."""

import json
import os
from datetime import UTC, datetime
from importlib import import_module
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any

import httpx
import pytest

from web_openness.client import SiteClient
from web_openness.config import ScanConfig

URL = "https://example.org/"


@pytest.fixture
def fidelity(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1]))
    return import_module("scripts.pilot_fidelity")


def observation() -> tuple[SimpleNamespace, dict[str, Any], dict[str, Any]]:
    evidence = SimpleNamespace(content_sha256="page", started_at=datetime.now(UTC))
    state = dict(
        outcome="html",
        settled=True,
        same_text=True,
        sha256="page",
        at=evidence.started_at.isoformat(),
        served_assets=1,
        browser_region="article",
        browser_prose="changed",
        visible={"login": True},
    )
    inspection = dict(
        region="article",
        prose="changed",
        settled=True,
        paragraphs_laid_out=True,
        visible={"login": True},
        controls_checked=True,
        login={"credential": True},
    )
    return SimpleNamespace(evidence=evidence, requested_url=URL), state, inspection


@pytest.mark.parametrize(
    "key,bad",
    [
        ("sha256", "other"),
        ("at", "earlier"),
        ("served_assets", 2),
        ("outcome", "challenge"),
        ("error", "navigation_blocked"),
        ("settled", False),
        ("comparison_stopped", True),
    ],
)
def test_require_both_arms_from_same_visit(fidelity: ModuleType, key: str, bad: object) -> None:
    page, state, inspection = observation()
    for control, reader in ((state | {key: bad}, state.copy()), (state, state | {key: bad})):
        fidelity._confirm(page, control, reader, inspection)
        assert "paragraphs_laid_out" not in reader and "controls_checked" not in reader


def test_only_upgrade_the_independently_confirmed_measure(fidelity: ModuleType) -> None:
    page, state, inspection = observation()
    for difference in ({"region": "main"}, {"prose": "unchanged"}, {"paragraphs_laid_out": False}):
        reader = state.copy()
        fidelity._confirm(page, state, reader, inspection | difference)
        assert reader["controls_checked"] and "paragraphs_laid_out" not in reader
    for other in (
        {"login": {"button": True}},
        {"visible": {"login": False}},
        {"controls_checked": False},
    ):
        reader = state.copy()
        fidelity._confirm(page, state, reader, inspection | other)
        assert reader["paragraphs_laid_out"] and "controls_checked" not in reader
    reader = state.copy()
    fidelity._confirm(page, state, reader, inspection | {"settled": False})
    assert reader == state


@pytest.mark.parametrize("reuse", [True, False])
async def test_inspection_is_transient_and_requires_the_same_files(
    fidelity: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    reuse: bool,
) -> None:
    page, state, inspection = observation()
    context = SimpleNamespace(domain="example.org", page_url=URL)
    script = URL + "app.js"
    monkeypatch.setattr(fidelity, "_asset_plan", lambda *a, **kw: ({script: ("script", None)}, ()))
    monkeypatch.setattr(fidelity.follow, "_available", lambda *a: True)
    monkeypatch.setattr(fidelity, "policy_allows", lambda *a: True)
    monkeypatch.setattr(fidelity, "challenge_actions", lambda *a: [])
    calls = []

    async def get(url: str, **options: Any) -> SimpleNamespace:
        calls.append(url)
        return SimpleNamespace(status_code=200)

    engine = fidelity.reference.paired.PairedBrowser
    first, other = engine(asset_policy="site"), engine(asset_policy="site")

    async def observe(doc: Any, fetch: Any, **kw: Any) -> dict[str, Any]:
        assert await fetch(URL) is doc
        row = state | dict(text_sha256="transient")
        if "inspect" in kw:
            assert kw["inspect"] is import_module("scripts.pilot_corroboration").inspect
            row["inspection"] = inspection | {"private": "transient"}
            if reuse:
                assert await fetch(script)
            assert await fetch(URL + "new.js") is None
        else:
            assert await fetch(script)
        return row

    monkeypatch.setattr(first, "observe", observe)
    monkeypatch.setattr(other, "observe", observe)
    reader, collector = await fidelity.compare(
        page, context, first, SimpleNamespace(get=get), lambda: True, [], desktop=other
    )
    assert calls == [script]
    assert "transient" not in json.dumps([reader, collector])
    assert "inspection" not in reader and "inspection" not in collector
    assert bool(reader.get("controls_checked")) is reuse
    assert bool(reader.get("paragraphs_laid_out")) is reuse


@pytest.mark.skipif(os.getenv("WOI_BROWSER_TESTS") != "1", reason="opt-in Chromium")
async def test_independent_dom_check_reads_real_rendered_controls(fidelity: ModuleType) -> None:
    fixtures = {
        "/show": """<article><p>Old words</p></article>
            <script>document.querySelector('p').textContent='Updated words'</script>
            <form action='/login'><input type='password'></form>""",
        "/hidden": """<main><p style='opacity:0'>Hidden words</p><p>Other words</p></main>
            <form action='/signin'><button>Sign in</button></form>""",
    }
    transport = httpx.MockTransport(
        lambda req: httpx.Response(
            200, headers={"content-type": "text/html"}, text=fixtures[req.url.path]
        )
    )
    results = {}
    async with (
        SiteClient(ScanConfig(request_delay_seconds=0), transport=transport) as client,
        fidelity.reference.paired.PairedBrowser(
            asset_policy="site", settle_ms=25, compare_text=True
        ) as engine,
    ):
        for path in fixtures:
            page = await client.get(URL[:-1] + path)
            context = SimpleNamespace(domain="example.org", page_url=page.requested_url)
            statuses: list[int] = []
            reader, control = await fidelity.compare(
                page, context, engine, SimpleNamespace(), lambda: True, statuses, desktop=engine
            )
            assert not statuses and control["settled"] and reader["same_text"]
            results[path] = reader
    assert results["/show"]["browser_prose"] == "changed"
    assert results["/show"]["paragraphs_laid_out"] and results["/show"]["controls_checked"]
    assert results["/hidden"]["visible"]["login"]
    assert "controls_checked" not in results["/hidden"]
    assert "paragraphs_laid_out" not in results["/hidden"]
    assert not any(token in json.dumps(results) for token in ("words", "inspection", "text_sha256"))
