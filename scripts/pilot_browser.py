"""Replay saved HTML in fresh, offline Chromium contexts. No browser network path.

Only an existing capture and optional cached assets are fulfilled. Counts describe
this replay, not a full live browser, a reader's entitlement or working tools.
"""

import asyncio
import hashlib
import json
import re
from collections import Counter
from contextlib import AsyncExitStack
from urllib.parse import urlsplit

from web_openness.agent_capabilities import tool_capabilities
from web_openness.article_text import MAX_DOCUMENT_CHARS, article_fingerprint, main_fingerprint
from web_openness.domains import registrable_domain
from web_openness.playwright_worker import (
    _DOCUMENT_COUNTS_SCRIPT,
    _VISIBLE_MARKERS_SCRIPT,
    MARKER_SELECTORS,
)
from web_openness.safety import validate_public_url

# No credentials, arbitrary query strings or alternate ports.
_ASSET = re.compile(r"/[A-Za-z0-9_/@.~-]{1,480}\.(?:m?js|css)\Z")
_STATIC_HOST = re.compile(r"(?:assets?|cdn|css|js|static|styles?|scripts?)\d{0,2}")
# Opt-in: build paths can contain literal punctuation or escaped spaces/brackets.
# Do not decode arbitrary escapes, especially encoded slashes, dots or percent signs.
_SITE_ASSET = re.compile(r"/(?:[A-Za-z0-9_/@.~+()-]|%20|%5[BbDd])+\.(?:m?js|css)\Z")
_SITE_HOST = re.compile(
    r"media|(?:assets?|static|files)-cdn|static-assets?|cdn-[a-z]{2}(?:west|east|central)\d"
)
_WEBMCP = re.compile(r"/webmcp(?:[._-][a-zA-Z0-9_-]+)?\.m?js\Z", re.I)
_CSP = (
    "sandbox allow-scripts allow-same-origin; object-src 'none'; frame-src 'none'; "
    "worker-src 'none'; form-action 'none'; connect-src 'none'"
)


def replay_key(url: str, html: str) -> str:
    return hashlib.sha256(url.encode() + b"\0" + html.encode()).hexdigest()


def webmcp_script(url: str) -> bool:
    return bool(_WEBMCP.search(url))


def static_type(url, *, site_assets=False):
    """A canonical, query-free HTTPS file path. This grants no origin permission."""
    try:
        dst = urlsplit(url)
        if (
            dst.netloc == dst.hostname
            and url == f"https://{dst.netloc}{dst.path}"
            and (
                _ASSET.fullmatch(dst.path)
                or (site_assets and len(dst.path) <= 485 and _SITE_ASSET.fullmatch(dst.path))
            )
            and not {".", ".."}.intersection(dst.path.split("/"))
            and "//" not in dst.path
        ):
            return "stylesheet" if dst.path.endswith(".css") else "script"
    except ValueError:
        pass
    return None


def asset_type(page, url, *, expanded_assets=False, site_assets=False):
    """Exact HTTPS origin by default; a separate pilot can check static sibling hosts."""
    kind = static_type(url, site_assets=site_assets)
    if not kind:
        return None
    try:
        src, dst = urlsplit(page), urlsplit(url)
        if src.scheme != "https" or src.netloc != src.hostname:
            return None
        if src.hostname == dst.hostname:
            return kind
        if expanded_assets:
            root = registrable_domain(src.hostname)
            label = dst.hostname.removesuffix("." + root)
            if registrable_domain(dst.hostname) == root and (
                dst.hostname in {root, "www." + root}
                or _STATIC_HOST.fullmatch(label)
                or (site_assets and _SITE_HOST.fullmatch(label))
            ):
                return kind
    except ValueError:
        pass
    return None


def _prose(html, counts):
    for region, fingerprint in (("article", article_fingerprint), ("main", main_fingerprint)):
        rendered = fingerprint(counts[region + "Html"] or "")
        if rendered and (source := fingerprint(html)):
            return region, "unchanged" if rendered == source else "changed"
    return None, None


async def _snapshot(session, *, agent_script="null", compare_text=False):
    # Read the DOM in an isolated world: page scripts cannot replace our selectors.
    frame = (await session.send("Page.getFrameTree"))["frameTree"]["frame"]["id"]
    world = await session.send("Page.createIsolatedWorld", {"frameId": frame})
    result = await session.send(
        "Runtime.evaluate",
        {
            "contextId": world["executionContextId"],
            "returnByValue": True,
            "expression": f"""({{
                supported: !!(document.modelContext ?? navigator.modelContext)?.registerTool,
                agent: {agent_script},
                text: {"document.body?.innerText ?? ''" if compare_text else "null"},
                visible: ({_VISIBLE_MARKERS_SCRIPT})({json.dumps(MARKER_SELECTORS)}),
                counts: ({_DOCUMENT_COUNTS_SCRIPT})({MAX_DOCUMENT_CHARS})
            }})""",
        },
    )
    if "exceptionDetails" in result:
        raise ValueError("DOM inspection failed")
    return frame, result["result"]["value"]


async def _webmcp(session, frame, supported, complete):
    tools = {}

    def added(event):
        for tool in event["tools"]:
            if tool.get("frameId") == frame:
                tools[tool["name"]] = (
                    "backendNodeId" in tool,
                    tool.get("annotations", {}).get("readOnly") is True,
                )

    def removed(event):
        for tool in event["tools"]:
            if tool.get("frameId") == frame:
                tools.pop(tool["name"], None)

    if supported:
        from playwright.async_api import Error

        # Enabling the native domain enumerates *currently registered* tools.
        # Never inject a polyfill, invoke tools, or persist names or schemas.
        session.on("WebMCP.toolsAdded", added)
        session.on("WebMCP.toolsRemoved", removed)
        try:
            await session.send("WebMCP.enable")
        except Error:
            supported = False
    if not supported:
        return dict(supported=False, complete=False, registered=None)
    declarative = sum(form for form, _ in tools.values())
    return dict(
        supported=True,
        complete=complete,
        registered=len(tools),
        capabilities=tool_capabilities(tools),
        declarative=declarative,
        scripted=len(tools) - declarative,
        read_only=sum(hint for _, hint in tools.values()),
    )


class SavedBrowser:
    """Share only the browser process, never storage or a page, across captures."""

    def __init__(self, *, settle_ms=150, timeout=6, channel=None, enable_webmcp=False):
        self.settle_ms = settle_ms
        self.timeout = timeout
        self.channel = channel
        self.enable_webmcp = enable_webmcp or channel is None

    async def __aenter__(self):
        from playwright.async_api import async_playwright

        async with AsyncExitStack() as stack:
            runtime = await stack.enter_async_context(async_playwright())
            self.browser = await runtime.chromium.launch(
                channel=self.channel,
                chromium_sandbox=True,
                args=[
                    *(["--enable-blink-features=WebMCP"] if self.enable_webmcp else []),
                    "--host-resolver-rules=MAP * ~NOTFOUND",
                    "--proxy-server=http://offline.invalid:9",
                    "--proxy-bypass-list=<-loopback>",
                    "--disable-quic",
                    "--force-webrtc-ip-handling-policy=disable_non_proxied_udp",
                ],
            )
            stack.push_async_callback(self.browser.close)
            self.cleanup = stack.pop_all()
        return self

    async def __aexit__(self, *args):
        await self.cleanup.aclose()

    async def observe(self, url, html, *, assets=None):
        from playwright.async_api import Error

        await validate_public_url(url, resolve_dns=False)
        try:
            async with (
                asyncio.timeout(self.timeout),
                await self.browser.new_context(
                    offline=True, accept_downloads=False, service_workers="block"
                ) as context,
            ):
                row = await self._render(context, url, html, assets or {})
        except (Error, TimeoutError, ValueError, AssertionError) as exc:
            row = {"error": type(exc).__name__}
        return {"mode": "offline_replay", "chromium": self.browser.version, **row}

    async def _render(self, context, url, html, assets):
        from playwright.async_api import Error

        page = await context.new_page()
        session = await context.new_cdp_session(page)
        blocked = Counter()
        candidates = []
        served = set()
        document = False

        async def fulfill(route):
            nonlocal document
            req = route.request
            kind = req.resource_type
            if req.method == "GET" and kind == "document" and not document and req.url == url:
                document = True
                return await route.fulfill(
                    content_type="text/html;charset=utf-8",
                    headers={"Content-Security-Policy": _CSP, "X-DNS-Prefetch-Control": "off"},
                    body=html,
                )
            if req.method == "GET" and kind == asset_type(url, req.url):
                if req.url in assets and req.url not in served and len(served) < 3:
                    served.add(req.url)
                    mime = "text/javascript" if kind == "script" else "text/css"
                    return await route.fulfill(content_type=mime, body=assets[req.url])
                if req.url not in candidates:
                    if webmcp_script(req.url):
                        candidates.insert(0, req.url)
                        del candidates[4:]
                    elif len(candidates) < 4:
                        candidates.append(req.url)
            blocked[kind] += 1
            await route.abort("blockedbyclient")

        async def route_request(route):
            try:
                await fulfill(route)
            except Error:
                blocked["route_error"] += 1

        def issue(event):
            # A caught fetch rejection can be denied by CSP *before* a route exists.
            if event["issue"]["code"] == "ContentSecurityPolicyIssue":
                blocked["csp"] += 1

        session.on("Audits.issueAdded", issue)
        await session.send("Audits.enable")
        await context.route("**/*", route_request)
        await page.goto(url, wait_until="domcontentloaded")
        await page.wait_for_timeout(self.settle_ms)
        if not document or page.url.partition("#")[0] != url:
            return {"error": "navigation_blocked"}
        frame, state = await _snapshot(session)
        region, prose = _prose(html, state["counts"])
        errors = len(await page.page_errors())
        complete = not errors and not (blocked.keys() - {"image", "font", "media"})
        return dict(
            visible_text_chars=state["counts"]["visibleTextChars"],
            region=region,
            prose=prose,
            visible={k: bool(v) for k, v in state["visible"].items()},
            webmcp=await _webmcp(session, frame, state["supported"], complete),
            complete=complete,
            blocked=dict(blocked),
            script_errors=errors,
            cached_assets=len(served),
            candidates=candidates,
        )
