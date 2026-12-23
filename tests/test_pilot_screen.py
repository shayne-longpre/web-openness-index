"""Distinguish reproducible text, frontmost text, and complete page loads."""

import json
import os
from importlib import import_module
from pathlib import Path
from types import ModuleType
from typing import Any

import httpx
import pytest

from web_openness.client import SiteClient
from web_openness.config import ScanConfig


@pytest.fixture
def screen(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1]))
    return import_module("scripts.pilot_screen")


def test_text_agreement_requires_honest_nonempty_pairs(screen: ModuleType) -> None:
    text = "A paragraph with enough characters"
    a = dict(text=text, hits=[text])
    assert screen.compare(a, None) == "unstable"
    assert screen.compare(a, dict(a, text="x" * len(text))) == "different"
    assert screen.compare(a, dict(a, hits=[])) == "text_only"
    assert screen.compare(a, dict(a, hits=["different run"])) == "text_only"
    assert screen.compare(a, a) == "frontmost"
    blank = dict(text="   ", hits=[])
    assert screen.compare(blank, blank) == "blank"


def test_current_view_never_borrows_an_earlier_visit(screen: ModuleType) -> None:
    evidence = screen.evidence
    assert not evidence.complete({"complete": True, "settled": False})
    assert not evidence.complete({"complete": True, "outcome": "refused"})
    assert not evidence.complete({"complete": True, "blocked": {"script": 1}})


@pytest.mark.skipif(os.getenv("WOI_BROWSER_TESTS") != "1", reason="local browser fixtures")
async def test_frontmost_run_and_resource_failure_are_distinct(screen: ModuleType) -> None:
    text = "A visible sentence on the landing page"
    cases = {
        "/visible": (f"<p>{text}</p>", "frontmost"),
        "/opaque": (f"<p>{text}</p><div style='position:fixed;inset:0'></div>", "text_only"),
        "/lower": (f"<p style='margin-top:200vh'>{text}</p>", "text_only"),
        "/opacity": (f"<p style='opacity:0'>{text}</p>", "text_only"),
        "/transparent": (f"<p style='color:transparent'>{text}</p>", "text_only"),
        "/menu": ("<nav>Menu</nav>", "text_only"),
        "/hidden": (f"<p hidden>{text}</p>", "blank"),
        "/active": (f"<script src='/unavailable.js'></script><p>{text}</p>", "frontmost"),
        "/delay": (
            f"<p>{text}</p><script>setInterval(()=>document.body.append('a'),50)</script>",
            "unstable",
        ),
    }

    def fixture(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200, text=cases[request.url.path][0], headers={"content-type": "text/html"}
        )

    async with (
        SiteClient(
            ScanConfig(request_delay_seconds=0, request_budget=len(cases)),
            transport=httpx.MockTransport(fixture),
        ) as client,
        screen.ref.paired.PairedBrowser(settle_ms=40) as observer,
        screen.ref.paired.chrome.SavedBrowser() as other,
    ):
        for path, (_, outcome) in cases.items():
            page = await client.get("https://example.org" + path)
            result = await screen.measure(observer, other.browser, page, recover=True)
            assert result["result"] == outcome, path
            assert text not in json.dumps(result) and "text_sha256" not in json.dumps(result)
            if path == "/delay":
                assert "view" not in result
                continue
            view = result["view"]
            assert view["complete"] is False
            assert result["missing"] is (path == "/active")
            if path in ("/visible", "/active"):
                m = dict(
                    cells={k: {"status": "unknown"} for k in screen.evidence.KEYS},
                    html_sha256=view["sha256"],
                    at=view["at"],
                )
                row: dict[str, Any] = dict(project=m, ever_measured=[])
                with pytest.raises(ValueError, match="invalid recovered"):
                    screen.attach(row, dict(view, sha256="another"), page)
                with pytest.raises(ValueError, match="invalid recovered"):
                    screen.attach(row, dict(view, at="old visit"), page)
                screen.attach(row, view, page)
                assert row["project"]["cells"][screen.evidence.GATES]["status"] != "no_evidence"
                with pytest.raises(ValueError, match="invalid recovered"):
                    screen.attach(row, view, page)
