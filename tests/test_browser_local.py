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
def fixture_url() -> Iterator[str]:
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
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
            self.send_response(200)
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
        self.request_count += 1
        return AuthorizedBrowserRequest(url, ("127.0.0.1",), False)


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
