"""Compare a normal Chromium page to the research observer on the same offline files."""

import os
from importlib import import_module
from pathlib import Path
from typing import Any

import httpx
import pytest

from web_openness.client import SiteClient
from web_openness.config import ScanConfig

pytestmark = pytest.mark.skipif(os.getenv("WOI_BROWSER_TESTS") != "1", reason="opt-in Chromium")
HOME = "https://www.example.org/"
SCRIPT = "https://static.example.org/story.js?202612"
STYLE = HOME + "article.css?1.2.3"
OFFER = '<aside id="paywall">Subscribe to continue</aside>'


async def test_reference_prose_ignores_dialogs_and_does_not_execute_html(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1]))
    sample = import_module("scripts.pilot_work_sample")
    async with sample.pilot_browser.SavedBrowser() as engine:
        context = await engine.browser.new_context(offline=True, service_workers="block")
        page = await context.new_page()
        prose = f"<p>{'word ' * 100}</p><p>Next</p>"
        hidden = f"<dialog>{prose}</dialog><div style='display:none'>{prose}</div>"
        body = f"<article><p>Intro</p>{hidden}<script>window.ran=true</script></article>"
        assert await page.evaluate(sample.DOM_PROSE, body) == "short"
        assert not await page.evaluate("window.ran")
        assert await page.evaluate(sample.DOM_PROSE, body * 2) == "unscoped"
        assert await page.evaluate(sample.DOM_PROSE, "<article></article>") == "none"
        assert await page.evaluate(sample.DOM_PROSE, f"<article>{prose}</article>") == "substantial"
        await context.close()


async def reference(files: dict[str, tuple[str, str]]) -> tuple[str, bool, bool]:
    """Use text a reader would see, not the collector's selectors or fingerprints."""
    api = import_module("playwright.async_api")

    async def serve(route: Any) -> None:
        mime, text = files[route.request.url]
        await route.fulfill(content_type=mime, body=text)

    async with (
        api.async_playwright() as playwright,
        await playwright.chromium.launch(
            chromium_sandbox=True, args=["--host-resolver-rules=MAP * ~NOTFOUND"]
        ) as browser,
        await browser.new_context(offline=True, service_workers="block") as context,
    ):
        await context.route("**/*", serve)
        page = await context.new_page()
        await page.goto(HOME, wait_until="load")
        return (
            await page.locator("p").inner_text(),
            await page.get_by_text("Subscribe to continue", exact=True).is_visible(),
            bool(await page.page_errors()),
        )


@pytest.mark.parametrize(
    ("markup", "script", "style", "expected"),
    [
        ("", "void 0", "p {color: navy}", ("Before", False, False)),
        (
            "",
            "document.querySelector('p').textContent='After';"
            f"document.body.insertAdjacentHTML('beforeend', '{OFFER}');",
            "aside {color: navy}",
            ("After", True, False),
        ),
        (OFFER, "void 0", "aside {display:none}", ("Before", False, False)),
        ("", "throw new Error('fixture failure')", "p {color: navy}", ("Before", False, True)),
    ],
    ids=["open", "script-adds-gate", "css-hides-gate", "script-fails"],
)
async def test_expanded_observer_matches_independent_chromium(
    monkeypatch: pytest.MonkeyPatch,
    markup: str,
    script: str,
    style: str,
    expected: tuple[str, bool, bool],
) -> None:
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1]))
    paired = import_module("scripts.paired_browser")
    html = (
        f'<link rel="stylesheet" href="{STYLE}"><main><p>Before</p></main>{markup}'
        f'<script src="{SCRIPT}"></script>'
    )
    files = {
        HOME: ("text/html", html),
        SCRIPT: ("text/javascript", script),
        STYLE: ("text/css", style),
    }
    truth = await reference(files)
    assert truth == expected

    def respond(request: httpx.Request) -> httpx.Response:
        mime, body = files[str(request.url)]
        return httpx.Response(200, headers={"content-type": mime}, text=body)

    async with (
        SiteClient(
            ScanConfig(request_delay_seconds=0), transport=httpx.MockTransport(respond)
        ) as client,
        paired.PairedBrowser(settle_ms=50) as observer,
    ):
        row = await observer.observe(await client.get(HOME), client.get, expanded_assets=True)
    text, gate, failed = truth
    assert row["served_assets"] == 2
    assert row["browser_prose"] == ("changed" if text != "Before" else "unchanged")
    assert row["visible"]["paywall"] is gate
    assert bool(row["script_errors"]) is failed
    assert row["complete"] is not failed
