"""Optional real Chromium tests against a loopback-only fixture, never public sites."""

import os
import threading
from collections.abc import Iterator
from contextlib import suppress
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

import pytest

from web_openness.article_text import article_fingerprint
from web_openness.browser_policy import (
    AuthorizedBrowserRequest,
    BrowserPolicy,
    BrowserPolicyError,
    BrowserRequestGate,
)
from web_openness.playwright_worker import PlaywrightBrowserWorker

pytestmark = pytest.mark.skipif(
    os.getenv("WOI_BROWSER_TESTS") != "1", reason="opt-in local Chromium"
)


@pytest.fixture
def hits() -> list[str]:
    return []


@pytest.fixture
def fixture_url(hits: list[str]) -> Iterator[str]:
    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            hits.append(self.path)
            self.send_response(204)
            self.end_headers()

        def do_GET(self) -> None:
            hits.append(self.path)
            if self.path in {"/redirect", "/permitted"}:
                self.send_response(302)
                self.send_header(
                    "Location", "/forbidden" if self.path == "/redirect" else "/assets"
                )
                self.end_headers()
                return
            body = (
                b"<html><title>Fixture</title>"
                b'<div class="paywall" style="display:none">Hidden</div>'
                b'<div style="opacity:0"><div id="paywall">Transparent parent</div></div>'
                b'<h2 id="how-to-add-a-paywall">Documentation</h2>'
                b'<div style="visibility:hidden"><div class="g-recaptcha">Hidden</div></div>'
                b'<div id="onetrust-banner-sdk">Nonblocking banner</div>'
                b'<form action="/login"><input type="password"><button>Log in</button></form>'
            )
            if self.path == "/large":
                body += b"x" * 200_000
            if self.path == "/assets":
                body += b'<img src="/redirect">'
            if self.path == "/script":
                body += b"<script>fetch('/write',{method:'POST',body:'x'})</script>"
            if self.path == "/navigate":
                body += b"<script>setTimeout(() => location.replace('/missing'), 50)</script>"
            if self.path == "/missing":
                body += b'<iframe src="/static"></iframe>'
            if self.path == "/offer":
                body += b'<aside id="paywall-offer">Subscribe to continue reading.</aside>'
            if self.path in {"/static", "/dynamic"}:
                body += b"<article><p>Morning report</p></article>"
                if self.path == "/dynamic":
                    body += (
                        b"<script>document.querySelector('article p').textContent="
                        b"'Evening report'</script>"
                    )
            body += b"</html>"
            self.send_response(404 if self.path == "/missing" else 200)
            self.send_header("Content-Type", "text/html")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            # The byte-cap test intentionally closes the client.
            with suppress(BrokenPipeError, ConnectionResetError):
                self.wfile.write(body)

        def log_message(self, _format: str, *args: object) -> None:
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


class LoopbackFixtureGate(BrowserRequestGate):
    async def authorize(
        self,
        url: str,
        *,
        top_level_navigation: bool = False,
    ) -> AuthorizedBrowserRequest:
        # Test-only replacement: never permit this gate to reach an external host.
        if urlsplit(url).netloc != urlsplit(self.top_level_url).netloc:
            raise BrowserPolicyError("not the local fixture")
        if urlsplit(url).path == "/forbidden":
            raise BrowserPolicyError("path excluded by policy")
        self.request_count += 1
        return AuthorizedBrowserRequest(url, ("127.0.0.1",), False)


async def test_redirect_cannot_navigate_to_excluded_page(fixture_url: str, hits: list[str]) -> None:
    url = fixture_url + "/redirect"
    gate = LoopbackFixtureGate(url, BrowserPolicy(enabled=True))
    with pytest.raises(BrowserPolicyError):
        await PlaywrightBrowserWorker(user_agent="LocalFixture").render(url, gate)
    assert gate.request_count == 1
    assert hits == ["/redirect"]


async def test_redirected_assets_also_require_permission(fixture_url: str, hits: list[str]) -> None:
    url = fixture_url + "/permitted"
    gate = LoopbackFixtureGate(url, BrowserPolicy(enabled=True))
    result = await PlaywrightBrowserWorker(user_agent="LocalFixture").render(url, gate)
    assert result.final_url == fixture_url + "/assets"
    assert hits == ["/permitted", "/assets", "/redirect"]
    assert gate.request_count == 3 and result.blocked_request_count == 1


async def test_passive_browser_blocks_scripted_posts(fixture_url: str, hits: list[str]) -> None:
    url = fixture_url + "/script"
    gate = LoopbackFixtureGate(url, BrowserPolicy(enabled=True))
    result = await PlaywrightBrowserWorker(user_agent="LocalFixture").render(url, gate)
    assert hits == ["/script"]
    assert gate.request_count == 1 and result.blocked_request_count == 1


async def test_status_belongs_to_the_settled_main_document(
    fixture_url: str, hits: list[str]
) -> None:
    url = fixture_url + "/navigate"
    gate = LoopbackFixtureGate(url, BrowserPolicy(enabled=True))
    result = await PlaywrightBrowserWorker(user_agent="LocalFixture").render(url, gate)
    assert hits == ["/navigate", "/missing", "/static"]
    assert result.final_url == fixture_url + "/missing"
    assert result.status_code == 404  # Neither the initial page nor the iframe's 200.


@pytest.mark.parametrize(("path", "changed"), [("/static", False), ("/dynamic", True)])
async def test_same_length_article_edit_in_real_browser(
    fixture_url: str, path: str, changed: bool
) -> None:
    url = fixture_url + path
    result = await PlaywrightBrowserWorker(user_agent="LocalFixture", settle_milliseconds=0).render(
        url, LoopbackFixtureGate(url, BrowserPolicy(enabled=True))
    )
    assert result.article_fingerprint is not None
    assert (
        result.article_fingerprint
        != article_fingerprint("<article><p>Morning report</p></article>")
    ) == changed


@pytest.mark.asyncio
async def test_real_browser_distinguishes_hidden_marker_and_visible_banner(
    fixture_url: str,
) -> None:
    gate = LoopbackFixtureGate(fixture_url, BrowserPolicy(enabled=True))
    result = await PlaywrightBrowserWorker(user_agent="LocalFixture", settle_milliseconds=0).render(
        fixture_url, gate
    )
    assert result.title == "Fixture"
    assert result.markers["paywall"] == ()
    assert result.markers["cookie_wall"] == ("#onetrust-banner-sdk",)
    assert result.markers["login"]
    assert result.markers["captcha"] == ()


async def test_real_browser_recognizes_a_displayed_paywall_offer(fixture_url: str) -> None:
    url = fixture_url + "/offer"
    result = await PlaywrightBrowserWorker(user_agent="LocalFixture", settle_milliseconds=0).render(
        url, LoopbackFixtureGate(url, BrowserPolicy(enabled=True))
    )
    assert result.markers["paywall"] == ('[id^="paywall-" i]',)


@pytest.mark.asyncio
async def test_real_browser_transfer_cap_closes_cleanly(fixture_url: str) -> None:
    policy = BrowserPolicy(enabled=True, max_response_bytes=1000, max_total_response_bytes=2000)
    gate = LoopbackFixtureGate(fixture_url, policy)
    with pytest.raises(BrowserPolicyError, match="byte limit exceeded"):
        await PlaywrightBrowserWorker(user_agent="LocalFixture").render(
            fixture_url + "/large", gate
        )
