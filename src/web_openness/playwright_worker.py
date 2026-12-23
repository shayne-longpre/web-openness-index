import asyncio
from contextlib import AsyncExitStack, suppress
from datetime import UTC, datetime
from typing import Any, cast
from urllib.parse import urlsplit

from web_openness.article_text import MAX_DOCUMENT_CHARS, article_fingerprint, main_fingerprint
from web_openness.browser_policy import (
    BrowserPolicyError,
    BrowserRender,
    BrowserRequestGate,
)
from web_openness.safety import URLSafetyError

MARKER_SELECTORS: dict[str, tuple[str, ...]] = {
    "login": (
        'form[action*="login" i]',
        'form[action*="signin" i]',
        'form[action*="sign-in" i]',
    ),
    "paywall": (
        '[id="paywall" i]',
        '[id^="paywall-" i]',
        '[class~="paywall" i]',
        '[data-testid*="paywall" i]',
        "#tp-modal",
        ".piano-offer",
    ),
    "cookie_wall": (
        "#onetrust-banner-sdk",
        "#CybotCookiebotDialog",
        "#didomi-host",
        '[data-testid*="cookie-consent" i]',
    ),
    "captcha": (
        ".g-recaptcha",
        ".h-captcha",
        ".cf-turnstile",
        'iframe[src*="recaptcha" i]',
        'iframe[src*="hcaptcha" i]',
        'iframe[src*="challenges.cloudflare.com" i]',
    ),
}


_VISIBLE_MARKERS_SCRIPT = """
selectors => {
  const visible = element => {
    // The element's own computed opacity can be 1 inside a transparent parent.
    if (element.closest('[hidden], [inert], [aria-hidden=true i]')) return false;
    if (!element.checkVisibility({opacityProperty: true, visibilityProperty: true})) return false;
    const rect = element.getBoundingClientRect();
    return rect.width > 0 && rect.height > 0;
  };

  // A newsletter endpoint can contain "signin". Require a visible credential
  // field or an explicit sign-in button as well as the form action.
  function login(form) {
    const fields = form.querySelectorAll('input[type=password], input[autocomplete~="username" i]');
    if (Array.from(fields).some(e => !e.matches(':disabled') && visible(e))) return true;
    const buttons = form.querySelectorAll('button, input[type=submit]');
    return Array.from(buttons).some(e => !e.matches(':disabled') && visible(e) &&
      /^(?:log|sign)[ -]?in(?: |$)/i.test((e.innerText || e.value || '').trim()));
  }
  const result = {};

  for (const [category, categorySelectors] of Object.entries(selectors)) {
    result[category] = categorySelectors.filter(selector =>
      Array.from(document.querySelectorAll(selector)).some(el =>
        visible(el) && (category !== 'login' || login(el)))
    );
  }

  return result;
}
"""


_DOCUMENT_COUNTS_SCRIPT = """
limit => {
  const root = document.documentElement;
  const html = root?.outerHTML || '';
  function articleHtml() {
    if (html.length > limit || !root?.querySelector('article')) return '';
    const excluded = 'nav, aside, footer, header, script, style, template, noscript';
    const articles = [...root.querySelectorAll('article')].filter(a => !a.closest(excluded));
    if (!articles.length || articles.some(a => a.parentElement.closest('article'))) return '';
    const titled = articles.filter(a => [...a.querySelectorAll('h1')].some(h =>
      !h.closest('nav, aside, footer, script, style, template, noscript')));
    const article = articles.length === 1 ? articles[0] : titled.length === 1 ? titled[0] : null;
    if (!article) return '';
    const hosts = [article, ...article.querySelectorAll('*')].filter(e =>
      !e.closest(excluded) && e.shadowRoot);
    if (!hosts.length) return html;

    // outerHTML omits shadow trees. Support a narrow, inspectable case: an existing
    // paragraph host whose open shadow contains inline text/markup and no slots.
    // Do not flatten arbitrary widgets, assume slot fallback text, or mutate the page.
    const inline = new Set(['span','b','i','em','strong','small','code','a','br','abbr']);
    for (const host of hosts) {
      if (host.localName !== 'p' || host.shadowRoot.innerHTML.length > limit ||
          [...host.shadowRoot.querySelectorAll('*')].some(e =>
            !inline.has(e.localName) || e.shadowRoot)) return '';
    }
    let result = '<article>';
    for (const p of article.querySelectorAll('p')) {
      if (p.closest(excluded)) continue;
      result += p.shadowRoot ? '<p>' + p.shadowRoot.innerHTML + '</p>' : p.outerHTML;
      if (result.length + 10 > limit) return '';
    }
    return result + '</article>';
  }
  // Only use main as its own, distinctly named comparison on a page without articles.
  const main = html.length <= limit && !root?.querySelector('article')
    && root?.querySelector('main');
  const mainHtml = main && root.querySelectorAll('main').length === 1 &&
    ![main, ...main.querySelectorAll('*')].some(e => e.shadowRoot) ? html : '';
  return {documentChars: html.length, visibleTextChars: document.body?.innerText.length ?? 0,
          articleHtml: articleHtml(), mainHtml};
}
"""


class PlaywrightBrowserWorker:
    """Render one public page without clicking, typing, or retaining a profile."""

    def __init__(self, *, user_agent: str, settle_milliseconds: int = 500) -> None:
        if settle_milliseconds < 0:
            raise ValueError("settle_milliseconds must not be negative")

        self.user_agent = user_agent
        self.settle_milliseconds = settle_milliseconds

    async def render(
        self,
        target_url: str,
        request_gate: BrowserRequestGate,
    ) -> BrowserRender:
        try:
            from playwright.async_api import Error as PlaywrightError
            from playwright.async_api import Response, Route, async_playwright
        except ImportError as exc:  # pragma: no cover
            raise BrowserPolicyError(
                "browser collection requires the 'browser' optional dependency"
            ) from exc

        blocked_requests = 0
        transfer_error: BrowserPolicyError | None = None
        close_task: asyncio.Task[None] | None = None

        async with async_playwright() as playwright, AsyncExitStack() as cleanup:
            try:
                browser = await playwright.chromium.launch(headless=True)
            except PlaywrightError as exc:
                raise BrowserPolicyError(
                    "Chromium is unavailable; install it with 'playwright install chromium'"
                ) from exc
            cleanup.push_async_callback(browser.close)
            context = await browser.new_context(
                accept_downloads=False,
                java_script_enabled=True,
                service_workers="block",
                user_agent=self.user_agent,
                viewport={"width": 1280, "height": 720},
            )
            cleanup.push_async_callback(context.close)
            page = await context.new_page()

            def stop(error: BrowserPolicyError) -> None:
                nonlocal transfer_error, close_task
                if transfer_error is None:
                    transfer_error = error
                    close_task = asyncio.create_task(page.close())

            session = await context.new_cdp_session(page)
            await session.send("Network.enable")
            await session.send("Network.setCacheDisabled", {"cacheDisabled": True})

            def record_transfer(params: dict[str, Any]) -> None:
                response_id = params.get("requestId")
                length = params.get("encodedDataLength") or params.get("dataLength")
                if isinstance(response_id, str) and isinstance(length, (int, float)):
                    try:
                        request_gate.record_response_chunk(response_id, int(length))
                    except BrowserPolicyError as exc:
                        stop(exc)

            def reconcile_transfer(params: dict[str, Any]) -> None:
                response_id = params.get("requestId")
                length = params.get("encodedDataLength")
                if isinstance(response_id, str) and isinstance(length, (int, float)):
                    try:
                        request_gate.record_response_total(response_id, int(length))
                    except BrowserPolicyError as exc:
                        stop(exc)

            session.on("Network.dataReceived", record_transfer)
            session.on("Network.loadingFinished", reconcile_transfer)

            async def authorize(url: str, method: str, top_level: bool) -> None:
                if method not in {"GET", "HEAD"}:
                    raise BrowserPolicyError("non-read browser request")
                await request_gate.authorize(url, top_level_navigation=top_level)

            async def route_request(route: Route) -> None:
                nonlocal blocked_requests
                request = route.request
                top_level = False
                if request.is_navigation_request():
                    with suppress(PlaywrightError):
                        top_level = request.frame == page.main_frame
                try:
                    try:
                        await authorize(request.url, request.method, top_level)
                    except (BrowserPolicyError, URLSafetyError):
                        blocked_requests += 1
                        await route.abort("blockedbyclient")
                    else:
                        await route.continue_()
                except PlaywrightError as exc:
                    # Suppress only a closed-target error after our intentional stop.
                    if transfer_error is not None and page.is_closed() and _closed_target(exc):
                        return
                    # Event-handler exceptions do not reliably reach page.goto().
                    stop(BrowserPolicyError(f"browser routing failed: {exc}"))

            await context.route("**/*", route_request)

            # Playwright calls route_request only for the first hop. Pause each
            # Chromium redirect before it goes on the wire, including asset hops.
            async def check_redirect(event: dict[str, Any]) -> None:
                nonlocal blocked_requests
                request = {"requestId": event["requestId"]}
                try:
                    if "redirectedRequestId" in event:
                        try:
                            await authorize(
                                event["request"]["url"],
                                event["request"]["method"],
                                event["resourceType"] == "Document",
                            )
                        except (BrowserPolicyError, URLSafetyError):
                            blocked_requests += 1
                            await session.send(
                                "Fetch.failRequest", {**request, "errorReason": "BlockedByClient"}
                            )
                            return
                    await session.send("Fetch.continueRequest", request)
                except PlaywrightError as exc:
                    if not _closed_target(exc):
                        stop(BrowserPolicyError(f"browser redirect check failed: {exc}"))

            session.on("Fetch.requestPaused", check_redirect)
            await session.send("Fetch.enable")

            async def finish_routes() -> None:
                try:
                    if close_task is not None:
                        await close_task
                finally:
                    await context.unroute_all(behavior="wait")
                if transfer_error is not None:
                    raise transfer_error

            cleanup.push_async_callback(finish_routes)
            # A script or meta refresh may replace goto's document while we settle.
            document: Response | None = None

            def remember_document(response: Response) -> None:
                nonlocal document
                if response.request.is_navigation_request() and response.frame == page.main_frame:
                    document = response

            page.on("response", remember_document)
            try:
                await page.goto(target_url, wait_until="domcontentloaded")
                if self.settle_milliseconds:
                    await page.wait_for_timeout(self.settle_milliseconds)
                if transfer_error is not None:
                    raise transfer_error
                final_url = page.url
                parsed = urlsplit(final_url)
                if parsed.scheme not in {"http", "https"} or parsed.hostname is None:
                    raise BrowserPolicyError("browser navigation ended on a non-web error page")
                markers = _normalize_markers(
                    await page.evaluate(_VISIBLE_MARKERS_SCRIPT, MARKER_SELECTORS)
                )
                counts = await page.evaluate(_DOCUMENT_COUNTS_SCRIPT, MAX_DOCUMENT_CHARS)
                document_chars, visible_text_chars = _normalize_counts(counts)
                title = (await page.title()).strip()[:500] or None
                if transfer_error is not None:
                    raise transfer_error
                return BrowserRender(
                    final_url=final_url,
                    status_code=document.status
                    if document and document.url.partition("#")[0] == final_url.partition("#")[0]
                    else None,
                    title=title,
                    document_chars=document_chars,
                    visible_text_chars=visible_text_chars,
                    markers=markers,
                    observed_at=datetime.now(UTC),
                    blocked_request_count=blocked_requests,
                    article_fingerprint=article_fingerprint(counts["articleHtml"])
                    if isinstance(counts.get("articleHtml"), str)
                    else None,
                    main_fingerprint=main_fingerprint(counts["mainHtml"])
                    if counts.get("mainHtml")
                    else None,
                )
            except PlaywrightError as exc:
                if transfer_error is not None:
                    raise transfer_error from exc
                message = " ".join(str(exc).split())[:300]
                raise BrowserPolicyError(f"browser navigation failed: {message}") from exc


def _closed_target(error: Exception) -> bool:
    return "Target page, context or browser has been closed" in str(error)


def _normalize_markers(
    value: object,
) -> dict[str, tuple[str, ...]]:
    if not isinstance(value, dict):
        raise BrowserPolicyError("browser marker result had an invalid shape")

    raw = cast(dict[object, object], value)
    markers: dict[str, tuple[str, ...]] = {}

    for category in MARKER_SELECTORS:
        selected = raw.get(category, [])

        if not isinstance(selected, list):
            raise BrowserPolicyError("browser marker result had an invalid shape")

        if not all(isinstance(item, str) for item in selected):
            raise BrowserPolicyError("browser marker result had an invalid shape")

        markers[category] = tuple(sorted(cast(list[str], selected)))

    return markers


def _normalize_counts(value: object) -> tuple[int, int]:
    if not isinstance(value, dict):
        raise BrowserPolicyError("browser document result had an invalid shape")

    raw = cast(dict[object, object], value)

    document_chars = raw.get("documentChars")
    visible_text_chars = raw.get("visibleTextChars")

    if not isinstance(document_chars, int):
        raise BrowserPolicyError("browser document result had an invalid shape")

    if not isinstance(visible_text_chars, int):
        raise BrowserPolicyError("browser document result had an invalid shape")

    return max(0, document_chars), max(0, visible_text_chars)
