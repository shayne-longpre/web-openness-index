import asyncio
import sys
from types import ModuleType, SimpleNamespace
from typing import cast
from unittest.mock import AsyncMock, MagicMock

import pytest

from web_openness.browser_policy import BrowserPolicyError, BrowserRequestGate
from web_openness.playwright_worker import PlaywrightBrowserWorker


class FakePlaywrightError(Exception):
    pass


@pytest.fixture
def browser_api(monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    page = SimpleNamespace(
        url="https://example.org/",
        main_frame=object(),
        on=MagicMock(),
        is_closed=MagicMock(return_value=False),
        goto=AsyncMock(return_value=SimpleNamespace(status=200)),
        evaluate=AsyncMock(side_effect=[{}, {"documentChars": 100, "visibleTextChars": 50}]),
        title=AsyncMock(return_value="Example"),
        close=AsyncMock(),
    )
    session = SimpleNamespace(send=AsyncMock(), on=MagicMock())
    context = SimpleNamespace(
        new_page=AsyncMock(return_value=page),
        new_cdp_session=AsyncMock(return_value=session),
        route=AsyncMock(),
        unroute_all=AsyncMock(),
        close=AsyncMock(),
    )
    browser = SimpleNamespace(new_context=AsyncMock(return_value=context), close=AsyncMock())
    manager = AsyncMock()
    manager.__aenter__.return_value = SimpleNamespace(
        chromium=SimpleNamespace(launch=AsyncMock(return_value=browser))
    )
    api = ModuleType("playwright.async_api")
    api.Error = FakePlaywrightError  # type: ignore[attr-defined]
    api.Response = object  # type: ignore[attr-defined]
    api.Route = object  # type: ignore[attr-defined]
    api.async_playwright = lambda: manager  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "playwright", ModuleType("playwright"))
    monkeypatch.setitem(sys.modules, "playwright.async_api", api)
    gate = cast(BrowserRequestGate, SimpleNamespace(authorize=AsyncMock()))
    return SimpleNamespace(page=page, context=context, browser=browser, gate=gate, session=session)


@pytest.mark.asyncio
async def test_adapter_closes_context_and_browser_after_success(
    browser_api: SimpleNamespace,
) -> None:
    worker = PlaywrightBrowserWorker(user_agent="Test", settle_milliseconds=0)
    result = await worker.render("https://example.org/", browser_api.gate)
    assert result.title == "Example"
    browser_api.context.close.assert_awaited_once()
    browser_api.browser.close.assert_awaited_once()


@pytest.mark.asyncio
async def test_adapter_does_not_silence_abort_failure_on_live_page(
    browser_api: SimpleNamespace,
) -> None:
    browser_api.gate.authorize.side_effect = BrowserPolicyError("request denied")
    route = SimpleNamespace(
        request=SimpleNamespace(
            url="https://example.org/", method="GET", is_navigation_request=lambda: False
        ),
        abort=AsyncMock(side_effect=FakePlaywrightError("abort failed while page is open")),
    )

    async def navigate(*_args: object, **_kwargs: object) -> SimpleNamespace:
        callback = browser_api.context.route.call_args.args[1]
        await callback(route)
        return SimpleNamespace(status=200)

    browser_api.page.goto.side_effect = navigate
    worker = PlaywrightBrowserWorker(user_agent="Test", settle_milliseconds=0)
    with pytest.raises(BrowserPolicyError, match="abort failed while page is open"):
        await worker.render("https://example.org/", browser_api.gate)


@pytest.mark.asyncio
@pytest.mark.parametrize("target", ["context", "browser"])
async def test_adapter_reports_unexpected_cleanup_failure(
    browser_api: SimpleNamespace, target: str
) -> None:
    getattr(browser_api, target).close.side_effect = FakePlaywrightError("cleanup failed")
    worker = PlaywrightBrowserWorker(user_agent="Test", settle_milliseconds=0)
    with pytest.raises(FakePlaywrightError, match="cleanup failed"):
        await worker.render("https://example.org/", browser_api.gate)
    browser_api.browser.close.assert_awaited_once()


@pytest.mark.asyncio
async def test_setup_failure_still_closes_browser(browser_api: SimpleNamespace) -> None:
    browser_api.context.new_page.side_effect = FakePlaywrightError("setup failed")
    with pytest.raises(FakePlaywrightError, match="setup failed"):
        await PlaywrightBrowserWorker(user_agent="Test").render(
            "https://example.org/", browser_api.gate
        )
    browser_api.context.close.assert_awaited_once()
    browser_api.browser.close.assert_awaited_once()


@pytest.mark.asyncio
@pytest.mark.parametrize("denied", [False, True])
async def test_pending_route_after_transfer_close_preserves_budget_error(
    browser_api: SimpleNamespace,
    denied: bool,
) -> None:
    released = asyncio.Event()
    started = asyncio.Event()

    async def authorize(*_args: object, **_kwargs: object) -> None:
        started.set()
        await released.wait()
        if denied:
            raise BrowserPolicyError("denied")

    async def close() -> None:
        browser_api.page.is_closed.return_value = True
        released.set()

    browser_api.gate.authorize.side_effect = authorize
    browser_api.gate.record_response_chunk = MagicMock(
        side_effect=BrowserPolicyError("browser response byte limit exceeded")
    )
    browser_api.page.close.side_effect = close
    closed = FakePlaywrightError("Target page, context or browser has been closed")
    route = SimpleNamespace(
        request=SimpleNamespace(
            url="https://example.org/", method="GET", is_navigation_request=lambda: False
        ),
        abort=AsyncMock(side_effect=closed),
        continue_=AsyncMock(side_effect=closed),
    )

    async def navigate(*_args: object, **_kwargs: object) -> None:
        callback = browser_api.context.route.call_args.args[1]
        pending = asyncio.create_task(callback(route))
        await started.wait()
        listeners = dict(call.args for call in browser_api.session.on.call_args_list)
        listeners["Network.dataReceived"]({"requestId": "1", "dataLength": 1000})
        await pending
        raise closed

    browser_api.page.goto.side_effect = navigate
    with pytest.raises(BrowserPolicyError, match="response byte limit exceeded"):
        await PlaywrightBrowserWorker(user_agent="Test").render(
            "https://example.org/", browser_api.gate
        )
    browser_api.context.unroute_all.assert_awaited_once_with(behavior="wait")
    browser_api.context.close.assert_awaited_once()
    browser_api.browser.close.assert_awaited_once()
