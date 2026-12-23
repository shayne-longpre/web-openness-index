"""Browser navigation via a second, independent guarded GET, not a saved replay.

Chromium has no direct transport. Only the caller's paced research client can
fetch the document and a bounded set of declared scripts/styles. No cookies,
form values, tool names or page text are sent back by this observer.
"""

import asyncio
import hashlib
import re
from collections import Counter
from contextlib import suppress
from urllib.parse import urljoin, urlsplit

from web_openness.client import BROWSER_POLICIES, MAX_BROWSER_POLICY_CHARS, MAX_STORED_HEADER_CHARS
from web_openness.probes.provider_signals import challenge_actions
from web_openness.safety import validate_public_url
from web_openness.static_html import parse_static_html

if __package__:
    from . import pilot_browser as chrome
    from . import pilot_external_assets as external
    from .page_quality import is_interstitial
    from .pilot_assets import MIME, _Declarations
    from .replay_static_pilot import disposition
else:
    import pilot_browser as chrome
    import pilot_external_assets as external
    from page_quality import is_interstitial
    from pilot_assets import MIME, _Declarations
    from replay_static_pilot import disposition


# Observe affordances, not intent or functionality. Do not submit a search or question.
_AGENT = r"""(() => {
  function visible(selector) {
    return [...document.querySelectorAll(selector)].filter(e => {
      const r = e.getBoundingClientRect();
      return r.width && r.height && !e.closest('[inert],[aria-hidden=true]')
        && e.checkVisibility({opacityProperty:true, visibilityProperty:true});
    });
  }
  return {
    paragraphs: visible('main p, article p, [role=main] p').filter(p => p.innerText.trim()).length,
    forms: visible('form').length,
    search: visible('input[type=search], [role=searchbox], [role=search] input, search input')
      .filter(e => !e.matches(':disabled, [readonly], [aria-disabled=true], [type=submit]')).length,
    ask: visible('input, textarea, [role=textbox]').filter(e =>
      !e.matches(':disabled, [readonly], [aria-disabled=true], [type=submit]')
      && /^ask\b/i.test(e.getAttribute('aria-label') || e.placeholder || '')).length
  };
})()"""
_VERSION = re.compile(r"(?:v|ver|version|hash)=[a-zA-Z0-9_.-]{1,48}")
_BUILD = re.compile(
    r"(?:(?:rev|build|id|t|d)=)?(?:[0-9a-fA-F]{6,32}|v?\d{1,14}(?:\.\d{1,6}){0,3})", re.ASCII
)
_SITE_BUILD = re.compile(
    r"dpl=(?:dpl_[a-zA-Z0-9]{24,32}|[0-9a-f]{40})|(?:h|c|cb|cd|revision)=[0-9a-fA-F]{6,40}"
)
_IMPORT = re.compile(
    r"""\s*@import\s+(?:(url\()\s*)?(["']?)([a-zA-Z0-9_/.-]+\.css(?:\?[a-z0-9_=.-]{1,56})?)\2(?(1)\s*\))\s*;""",
    re.I,
)
_IGNORED = {"image", "font", "media"}
SITE_POLICIES = {"site", "reviewed"}
PRIORITY_POLICIES = SITE_POLICIES | {"critical"}
# A broken resource can trigger a tight retry loop inside the page. This is a
# limit on local browser events, separate from the much lower web request cap.
MAX_ROUTES = 2048


class _PageAssets(_Declarations):
    # Scripts are enabled. Markup inside raw text or inert subtrees cannot
    # authorize an otherwise undeclared browser request.
    CDATA_CONTENT_ELEMENTS = (
        *_Declarations.CDATA_CONTENT_ELEMENTS,
        "textarea",
        "title",
        "noscript",
        "iframe",
        "xmp",
        "noembed",
        "noframes",
    )

    def __init__(self):
        super().__init__()
        self.entries = {}
        self.anonymous = set()
        self.credentialed = set()
        self.inert = []

    def handle_endtag(self, tag):
        if self.inert and self.inert[-1] == tag:
            self.inert.pop()
        super().handle_endtag(tag)

    def handle_starttag(self, tag, attrs):
        if tag in {"template", "svg", "math", "plaintext"}:
            self.inert.append(tag)
        if self.inert:
            return
        super().handle_starttag(tag, attrs)
        if tag not in {"script", "link"}:
            return
        fields = dict(reversed(attrs))
        anonymous = (fields.get("crossorigin") or "").strip().lower() in {"", "anonymous"}
        if not anonymous:
            ref = fields.get("src" if tag == "script" else "href") or ""
            self.credentialed.add("https:" + ref if ref.startswith("//") else ref)
        if tag == "script":
            src = fields.get("src")
            kind = (fields.get("type") or "").strip().lower()
            priority = (fields.get("fetchpriority") or "").strip().lower()
            if not src or "nomodule" in fields or kind not in {"", "module", *MIME["script"]}:
                return
            if anonymous:
                self.anonymous.add(("script", src))
            if priority == "low":
                return
            if priority == "high":
                self.entries[src] = "high"
            elif kind == "module":
                self.entries.setdefault(src, "module")
        else:
            rel = (fields.get("rel") or "").lower().split()
            kind = (fields.get("as") or "").lower()
            if anonymous and "stylesheet" in rel:
                self.anonymous.add(("stylesheet", fields.get("href")))
            if "modulepreload" in rel or ("preload" in rel and kind in {"script", "style"}):
                self.links.append(
                    ("stylesheet" if kind == "style" else "script", fields.get("href") or "")
                )


def _asset_url(page_url, base, raw, kind, *, expanded_assets=False, site_assets=False):
    try:
        url = urljoin(base, raw)
    except ValueError:
        return None
    path, sep, version = url.partition("?")
    if (
        (
            not sep
            or _VERSION.fullmatch(version)
            or (expanded_assets and _BUILD.fullmatch(version))
            or (site_assets and _SITE_BUILD.fullmatch(version))
        )
        and chrome.asset_type(
            page_url, path, expanded_assets=expanded_assets, site_assets=site_assets
        )
        == kind
        and url != page_url
    ):
        return url
    return None


def _imports(page_url, url, css, *, expanded_assets=False, site_assets=False):
    """Accept only a bounded prefix of simple leading CSS @import statements."""
    offset = 0
    for _ in range(12):
        match = _IMPORT.match(css, offset)
        if not match or not (match[1] or match[2]):
            break
        if not expanded_assets and "?" in match[3]:
            break
        dep = _asset_url(
            page_url,
            url,
            match[3],
            "stylesheet",
            expanded_assets=expanded_assets,
            site_assets=site_assets,
        )
        if dep and (not site_assets or urlsplit(dep).netloc == urlsplit(url).netloc):
            yield dep
        offset = match.end()


def declared_assets(page, *, expanded_assets=False):
    """Limit outbound asset GETs to a finite list from the *new* page."""
    return _asset_plan(page, expanded_assets=expanded_assets)[0]


def _asset_plan(page, *, expanded_assets, policy="fifo", external_assets=None):
    """Reservations change ordering only; they cannot authorize a URL or initiate a GET."""
    parser = _PageAssets()
    if not parse_static_html(parser, page.text):
        return {}, ()
    allowed = {}
    site_assets = expanded_assets and policy in SITE_POLICIES
    pins = (
        external_assets.for_page(page.requested_url)
        if expanded_assets and policy == "reviewed"
        else {}
    )
    entries = {"high": set(), "module": set()}
    try:
        base = urljoin(page.requested_url, parser.base or "")
        for kind, raw in parser.links:
            if raw in pins:
                if (
                    (kind, raw) in parser.anonymous
                    and raw not in parser.credentialed
                    and chrome.static_type(raw) == kind
                ):
                    allowed[raw] = (kind, pins[raw])
                continue
            if url := _asset_url(
                page.requested_url,
                base,
                raw,
                kind,
                expanded_assets=expanded_assets,
                site_assets=site_assets,
            ):
                allowed[url] = (kind, None)
                if (
                    kind == "script"
                    and raw in parser.entries
                    and (site_assets or urlsplit(url).netloc == urlsplit(page.requested_url).netloc)
                ):
                    entries[parser.entries[raw]].add(url)
        for url, digest in parser.adapter_pins(page.requested_url).items():
            if digest:
                allowed[url] = ("script", digest)
            else:
                allowed.pop(url, None)
    except ValueError:
        return {}, ()
    if policy == "fifo":
        return allowed, ()
    pinned = [u for u, (_, digest) in allowed.items() if digest]
    reserved = pinned if len(pinned) == 1 else []
    if policy in PRIORITY_POLICIES:
        # Prefer a publisher's explicit hint. Otherwise use a single, unambiguous
        # module entry, never every preload in its dependency graph.
        entry = entries["high"] or entries["module"]
        if len(entry) == 1 and entry <= allowed.keys() and entry.isdisjoint(pinned):
            reserved.extend(entry)
    return allowed, tuple(reserved)


def _verified(response, url):
    return (
        response.requested_url == response.final_url == url
        and response.status_code == 200
        and not response.error
        and not response.truncated
        and response.body
        and hashlib.sha256(response.body).hexdigest() == response.evidence.content_sha256
    )


class _Bridge:
    """Authorize one document, serialize its dependencies and cancel late requests."""

    def __init__(
        self,
        page,
        fetch,
        limit,
        *,
        expanded_assets=False,
        cached_urls=None,
        reserve_adapter=False,
        asset_policy="fifo",
        external_assets=None,
    ):
        self.page, self.fetch, self.limit = page, fetch, limit
        self.expanded_assets = expanded_assets
        self.cached_urls = cached_urls
        self.asset_policy = "adapter" if reserve_adapter else asset_policy
        self.external_assets = external_assets
        self.external_urls = set()
        self.reserved = set()
        self.document = None
        self.allowed = {}
        self.cache = {}
        self.reasons = set()
        self.lock = asyncio.Lock()
        self.blocked = Counter()
        self.routes = 0
        self.stopped = False
        self.pending = set()
        self.row = dict(
            outcome="not_loaded",
            complete=False,
            asset_requests=0,
            served_assets=0,
            asset_limit=limit,
        )

    async def load(self, url, kind, origin=None):
        if kind == "document":
            if url != self.page.requested_url or self.row["outcome"] != "not_loaded":
                self.stopped = True
                self.row["error"] = "navigation_blocked"
                return None
            self.row["outcome"] = "pending"
            page = await self.fetch(url)
            if not page:
                self.row["outcome"] = "not_permitted"
                return None
            if page.requested_url != url:
                self.row["outcome"] = "wrong_document"
                return None
            self.row.update(
                status=page.status_code,
                outcome=disposition(page),
                sha256=page.evidence.content_sha256,
                at=page.evidence.started_at.isoformat(),
            )
            if self.row["outcome"] != "html":
                return None
            if not _verified(page, url):
                self.row["outcome"] = "unverified"
                return None
            if is_interstitial(page.text):
                self.row["outcome"] = "possible_interstitial"
                return None
            policy = page.headers.get("content-security-policy", "")
            if any(
                len(page.headers.get(key, "")) == MAX_STORED_HEADER_CHARS
                or len(page.headers.get(key, "")) >= MAX_BROWSER_POLICY_CHARS
                for key in BROWSER_POLICIES
            ):
                self.row["outcome"] = "incomplete_security_policy"
                return None
            self.document = page
            self.row["same_body"] = self.row["sha256"] == self.page.evidence.content_sha256
            self.allowed, priority = _asset_plan(
                page,
                expanded_assets=self.expanded_assets,
                policy=self.asset_policy,
                external_assets=self.external_assets,
            )
            if self.asset_policy == "reviewed":
                pins = self.external_assets.for_page(url)
                self.external_urls = self.allowed.keys() & pins.keys()
                self.row.update(external_declared=len(self.external_urls), external_served=0)
            if self.asset_policy in PRIORITY_POLICIES:
                self.row["asset_policy"] = self.asset_policy
                # Never hold the entire budget for scripts that might not run.
                priority = priority[: self.limit // 3]
            self.reserved = {
                u for u in priority if self.cached_urls is None or u in self.cached_urls
            }
            headers = {
                "Content-Security-Policy": ", ".join(filter(None, (chrome._CSP, policy))),
                "X-DNS-Prefetch-Control": "off",
            }
            for key in ("permissions-policy", "cross-origin-embedder-policy"):
                if key in page.headers:
                    headers[key] = page.headers[key]
            return dict(body=page.body, content_type=page.headers["content-type"], headers=headers)

        if origin is not None and origin != "https://" + urlsplit(self.page.requested_url).netloc:
            self.reasons.add("unexpected_origin")
            return None
        key = (url, kind, origin)
        if key in self.cache:
            return self.cache[key]
        if url not in self.allowed or self.allowed[url][0] != kind:
            self.reasons.add("undeclared_asset")
            return None
        # Offline comparison only: unavailable files do not consume the cache budget.
        # This filter cannot add to the document's own declarations.
        if self.cached_urls is not None and url not in self.cached_urls:
            self.reasons.add("asset_not_cached")
            return None
        if self.row["asset_requests"] >= self.limit:
            self.reasons.add("asset_budget")
            return None
        if (
            self.limit - self.row["asset_requests"] <= len(self.reserved)
            and url not in self.reserved
        ):
            self.reasons.add(self.asset_policy + "_reserved")
            return None
        self.reserved.discard(url)
        _, pin = self.allowed.pop(url)
        self.cache[key] = None  # Do not retry even on a second declaration.
        self.row["asset_requests"] += 1
        outside = url in self.external_urls
        if origin and not outside:
            asset = await self.fetch(url, asset_origin=origin)
        else:
            asset = await self.fetch(url)
        if asset is None:
            self.reasons.add("asset_unavailable")
            return None
        if challenge_actions(asset) != [] or asset.status_code in {401, 403, 429, 451, 503}:
            self.stopped = True
            self.row["asset_stop_status"] = asset.status_code
            self.reasons.add("asset_stop")
            return None
        media = asset.headers.get("content-type", "")
        if (
            not _verified(asset, url)
            or media.partition(";")[0].strip().lower() not in MIME[kind]
            or asset.body.lstrip().startswith(b"<")
        ):
            self.reasons.add("asset_transport" if asset.error else "asset_unusable")
            return None
        if pin and not external.matches(pin, asset):
            self.reasons.add("asset_integrity" if outside else "asset_unusable")
            return None
        # Preserve actual restrictions; never invent permission for a module or SRI request.
        headers = {
            k: asset.headers[k]
            for k in (
                "cross-origin-resource-policy",
                "access-control-allow-origin",
                "x-content-type-options",
            )
            if k in asset.headers
        }
        if urlsplit(url).netloc != urlsplit(self.page.requested_url).netloc:
            corp = headers.get("cross-origin-resource-policy", "").strip().lower()
            if (
                corp == "same-origin"
                or (outside and corp == "same-site")
                or any(len(value) >= MAX_STORED_HEADER_CHARS for value in headers.values())
            ):
                self.reasons.add("asset_policy")
                return None
            # Playwright's fulfill() grants CORS by default if the header is absent.
            # An empty allow-list preserves a missing grant for the browser's own check.
            headers.setdefault("access-control-allow-origin", "")
        # Only literal imports from verified stylesheets. Never treat script-generated
        # URLs, fonts, images or arbitrary CSS url(...) references as declarations.
        if kind == "stylesheet" and not outside:
            for dep in _imports(
                self.page.requested_url,
                url,
                asset.text,
                expanded_assets=self.expanded_assets,
                site_assets=self.asset_policy in SITE_POLICIES and self.expanded_assets,
            ):
                self.allowed.setdefault(dep, ("stylesheet", None))
        self.row["served_assets"] += 1
        if outside:
            self.row["external_served"] += 1
        self.cache[key] = dict(content_type=media, body=asset.body, headers=headers)
        return self.cache[key]

    def _origin(self, req):
        if (
            self.expanded_assets
            and req.resource_type in MIME
            and urlsplit(req.url).netloc != urlsplit(self.page.requested_url).netloc
        ):
            return req.headers.get("origin")
        return None

    async def route(self, route):
        from playwright.async_api import Error

        req = route.request
        self.routes += 1
        if self.routes == MAX_ROUTES + 1:
            self.stopped = True
            self.row.setdefault("error", "browser_event_limit")
            with suppress(Error):
                await route.abort("blockedbyclient")
            with suppress(Error):  # The frame may already be gone.
                await req.frame.page.close()
            return
        kind = req.resource_type
        origin = self._origin(req)
        if (
            not self.stopped
            and req.method == "GET"
            and (
                kind == "document"
                or req.url in self.allowed
                or (req.url, kind, origin) in self.cache
            )
        ):
            task = asyncio.current_task()
            self.pending.add(task)
            try:
                async with self.lock:
                    if not self.stopped and (reply := await self.load(req.url, kind, origin)):
                        return await route.fulfill(**reply)
                    if kind == "document":
                        self.stopped = True
                        self.row.setdefault("error", "document_not_rendered")
            except Exception as exc:
                # Playwright route exceptions otherwise escape the navigation task.
                self.stopped = True
                self.row["error"] = type(exc).__name__
            finally:
                self.pending.discard(task)
        elif not self.stopped and kind not in _IGNORED:
            if kind in MIME:
                origin = urlsplit(self.page.requested_url)
                target = urlsplit(req.url)
                self.reasons.add(
                    "cross_origin"
                    if (origin.scheme, origin.netloc) != (target.scheme, target.netloc)
                    else "undeclared_asset"
                )
            else:
                self.reasons.add("other_resource")
        self.blocked[kind] += 1
        try:
            await route.abort("blockedbyclient")
        except Error:
            # A discarded route must not turn into an unhandled driver error on another page.
            self.stopped = True
            self.row.setdefault("error", "route_failure")

    def failed(self, request):
        # Even a 200 can be rejected by the engine, e.g. missing CORS permission.
        if self.cache.get((request.url, request.resource_type, self._origin(request))):
            self.reasons.add("asset_rejected")


class PairedBrowser(chrome.SavedBrowser):
    def __init__(
        self,
        *,
        user_agent=None,
        timeout=140,
        settle_ms=750,
        expanded_assets=False,
        compare_text=False,
        desktop=False,
        asset_policy="fifo",
        external_assets=None,
    ):
        super().__init__(
            settle_ms=settle_ms, timeout=timeout, channel="chrome" if desktop else None
        )
        self.user_agent = user_agent
        if asset_policy != "fifo" and asset_policy not in PRIORITY_POLICIES:
            raise ValueError("unknown asset policy")
        if asset_policy == "reviewed":
            if not isinstance(external_assets, external.ExternalAssets):
                raise ValueError("reviewed assets require a validated manifest")
        elif external_assets is not None:
            raise ValueError("external assets require the reviewed policy")
        self.external_assets = external_assets
        self.asset_policy = asset_policy
        self.expanded_assets = expanded_assets
        self.compare_text = compare_text

    async def observe(
        self,
        page,
        fetch,
        *,
        max_assets=3,
        expanded_assets=None,
        cached_urls=None,
        reserve_adapter=False,
        inspect=None,
    ):
        from playwright.async_api import Error

        url = page.requested_url
        await validate_public_url(url, resolve_dns=False)
        if (
            not url.startswith("https://")
            or not 0 <= max_assets <= 12
            or not _verified(page, url)
            or disposition(page) != "html"
            or is_interstitial(page.text)
        ):
            raise ValueError("expected approved complete crawler HTML and bounded asset budget")
        if expanded_assets is None:
            expanded_assets = self.expanded_assets
        bridge = _Bridge(
            page,
            fetch,
            max_assets,
            expanded_assets=expanded_assets,
            cached_urls=cached_urls,
            reserve_adapter=reserve_adapter,
            asset_policy=self.asset_policy,
            external_assets=self.external_assets,
        )
        row = bridge.row
        context = None
        try:
            async with asyncio.timeout(self.timeout):
                # Chrome's normal online state matters to apps with an offline shell.
                # All browser traffic still hits the deny-by-default route and the
                # process has an unreachable proxy, no DNS, no WebRTC fallback.
                context = await self.browser.new_context(
                    offline=self.channel != "chrome",
                    accept_downloads=False,
                    service_workers="block",
                    user_agent=self.user_agent,
                )
                tab = await context.new_page()
                session = await context.new_cdp_session(tab)
                tab.on("requestfailed", bridge.failed)

                def issue(event):
                    if event["issue"]["code"] == "ContentSecurityPolicyIssue":
                        bridge.blocked["csp"] += 1

                session.on("Audits.issueAdded", issue)
                await session.send("Audits.enable")
                await context.route("**/*", bridge.route)
                await tab.goto(url, wait_until="load", timeout=0)
                await tab.wait_for_timeout(self.settle_ms)
                check_stability = self.channel == "chrome" or (
                    self.compare_text and self.asset_policy in SITE_POLICIES
                )
                if check_stability and not row.get("error"):
                    _, first = await chrome._snapshot(session, compare_text=True)
                    await tab.wait_for_timeout(1250)
                if tab.url.partition("#")[0] != url or "error" in row:
                    row.setdefault("error", "navigation_blocked")
                else:
                    frame, state = await chrome._snapshot(
                        session,
                        agent_script=_AGENT,
                        compare_text=self.compare_text or check_stability,
                    )
                    if check_stability:
                        row["settled"] = (
                            first["text"] == state["text"] and first["visible"] == state["visible"]
                        )
                        if not row["settled"]:
                            bridge.reasons.add("changing_page")
                    if self.compare_text:
                        # Transient equality check for offline reference runs only.
                        row["text_sha256"] = hashlib.sha256(state.pop("text").encode()).hexdigest()
                    if inspect:
                        # Offline comparison only. Never send the inspected page back to a site.
                        world = await session.send("Page.createIsolatedWorld", {"frameId": frame})
                        row["inspection"] = await inspect(
                            session, world["executionContextId"], page.text
                        )
                        if tab.url.partition("#")[0] != url:
                            row["error"] = "navigation_blocked"
                    region, prose = chrome._prose(page.text, state["counts"])
                    # Separate changed responses from JavaScript effects on the fresh body.
                    fresh_region, fresh_prose = chrome._prose(bridge.document.text, state["counts"])
                    errors = len(await tab.page_errors())
                    if errors:
                        bridge.reasons.add("script_error")
                    if bridge.pending:
                        bridge.reasons.add("pending")
                    if bridge.blocked["csp"]:
                        bridge.reasons.add("csp")
                    complete = not bridge.reasons and not (bridge.blocked.keys() - _IGNORED)
                    row.update(
                        agent=state["agent"],
                        visible_text_chars=state["counts"]["visibleTextChars"],
                        region=region,
                        prose=prose,
                        browser_region=fresh_region,
                        browser_prose=fresh_prose,
                        script_errors=errors,
                        visible={k: bool(v) for k, v in state["visible"].items()},
                        webmcp=await chrome._webmcp(session, frame, state["supported"], complete),
                        complete=complete,
                    )
        except (Error, TimeoutError, ValueError) as exc:
            row.setdefault("error", type(exc).__name__)
        finally:
            bridge.stopped = True
            for task in bridge.pending:
                task.cancel()
            await asyncio.gather(*bridge.pending, return_exceptions=True)
            if context is not None:
                try:
                    await asyncio.wait_for(context.close(), timeout=10)
                except (Error, TimeoutError):
                    row.setdefault("error", "context_close_failure")
        if "error" in row or bridge.reasons or bridge.blocked.keys() - _IGNORED:
            row["complete"] = False
            if "webmcp" in row:
                row["webmcp"]["complete"] = False
        return dict(
            mode="guarded_chromium",
            chromium=self.browser.version,
            blocked=dict(bridge.blocked),
            incomplete_reasons=sorted(bridge.reasons),
            **row,
        )
