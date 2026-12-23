import asyncio
import socket
import ssl

import httpx
import pytest

from web_openness.client import (
    MAX_COOKIE_NAMES,
    MAX_STORED_HEADER_CHARS,
    RequestBudgetExceeded,
    SiteClient,
)
from web_openness.config import ScanConfig
from web_openness.safety import URLSafetyError, validate_public_url


@pytest.mark.parametrize("render", [True, False])
async def test_browser_policy_headers_are_not_synthesized_or_saved_as_cors_evidence(
    render: bool,
) -> None:
    headers = {
        "cross-origin-embedder-policy": "require-corp",
        "cross-origin-resource-policy": "same-origin",
        "access-control-allow-origin": "https://www.example.org",
    }
    async with SiteClient(
        ScanConfig(request_delay_seconds=0),
        browser_policies=render,
        transport=httpx.MockTransport(lambda _: httpx.Response(200, headers=headers)),
    ) as client:
        result = await client.get("https://cdn.example.org/app.js")
    assert result.headers["cross-origin-embedder-policy"] == "require-corp"
    for name in ("cross-origin-resource-policy", "access-control-allow-origin"):
        assert result.headers.get(name) == (headers[name] if render else None)


@pytest.mark.parametrize(
    "charset",
    [b"hex", b"base64", b"idna", b"UTF-16", b"UTF-32", b"unicode_escape", b"bad\xff"],
)
async def test_bad_charset_cannot_abort_a_visit(charset: bytes) -> None:
    body = b"<p>caf\xc3\xa9</p>"

    def respond(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200, headers={b"content-type": b"text/html; charset=" + charset}, content=body
        )

    async with SiteClient(
        ScanConfig(request_delay_seconds=0), transport=httpx.MockTransport(respond)
    ) as client:
        result = await client.get("https://example.org/")
    assert result.body == body
    assert result.decoded_text() is None
    assert result.text == "<p>café</p>"


async def test_anonymous_fetch_does_not_send_a_cookie_from_a_previous_response() -> None:
    seen = []

    def respond(request: httpx.Request) -> httpx.Response:
        seen.append(request.headers.get("cookie"))
        if request.url.path == "/start":
            return httpx.Response(
                302, headers={"location": "/", "set-cookie": "id=private; Path=/"}
            )
        return httpx.Response(200, headers={"set-cookie": "session=another; Path=/"})

    async with SiteClient(
        ScanConfig(request_delay_seconds=0), transport=httpx.MockTransport(respond)
    ) as client:
        result = await client.get("https://example.org/start")
        assert result.cookie_names == ("id", "session")
        await client.get("https://example.org/next")
    assert seen == [None, None, None]


@pytest.mark.parametrize(
    "url",
    [
        "ftp://example.org/file",
        "https://user:secret@example.org/",
        "https://localhost/",
        "https://service.localhost/",
        "https://intranet/",
        "http://example.org:8080/",
        "http://127.0.0.1/",
        "http://10.0.0.1/",
        "http://169.254.1.1/",
        "http://224.0.0.1/",
        "http://240.0.0.1/",
        "http://0.0.0.0/",
        "http://[::1]/",
        "http://[fd00::1]/",
        "http://[fe80::1]/",
        "http://[ff02::1]/",
    ],
)
@pytest.mark.asyncio
async def test_unsafe_urls_never_reach_transport(url: str) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise AssertionError(f"unsafe request reached transport: {request.url}")

    async with SiteClient(
        ScanConfig(request_delay_seconds=0),
        transport=httpx.MockTransport(handler),
    ) as client:
        result = await client.get(url)

    assert result.status_code is None
    assert result.error is not None
    assert "URLSafetyError" in result.error
    assert client.records == []


@pytest.mark.asyncio
async def test_dns_answer_set_must_be_entirely_public() -> None:
    calls: list[tuple[str, int]] = []

    async def resolver(hostname: str, port: int) -> tuple[str, ...]:
        calls.append((hostname, port))
        return ("93.184.216.34", "10.0.0.4")

    with pytest.raises(URLSafetyError, match="not globally routable") as denied:
        await validate_public_url("https://example.org/path", resolver=resolver)

    assert denied.value.code == "NonPublicAddress"
    assert calls == [("example.org", 443)]


@pytest.mark.parametrize(
    "failure,expected",
    [
        (socket.gaierror(socket.EAI_NONAME, "no address"), "DNSNoAddress"),
        (socket.gaierror(socket.EAI_AGAIN, "try later"), "DNSTemporaryFailure"),
        (OSError("unknown resolver failure"), "DNSResolutionError"),
        (TimeoutError(), "DNSTimeout"),
        (None, "DNSNoAddress"),
    ],
)
async def test_dns_receipt_before_dispatch(
    monkeypatch: pytest.MonkeyPatch, failure: OSError | None, expected: str
) -> None:
    async def resolve(*args: object, **kwargs: object) -> list[object]:
        if failure:
            raise failure
        return []

    class NoDispatch(httpx.AsyncBaseTransport):
        async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
            raise AssertionError("DNS failed; no HTTP request permitted")

    monkeypatch.setattr(asyncio.get_running_loop(), "getaddrinfo", resolve)
    async with SiteClient(
        ScanConfig(request_delay_seconds=0, politeness_db_path=None), transport=NoDispatch()
    ) as client:
        result = await client.get("https://example.org/robots.txt")
    assert result.error and result.error.partition(":")[0] == expected
    assert result.status_code is None and not result.attempts and not client.records


async def test_dns_deadline_is_not_a_safety_rejection() -> None:
    async def stalled(host: str, port: int) -> tuple[str]:
        await asyncio.Event().wait()
        raise AssertionError("unreachable")

    with pytest.raises(URLSafetyError) as error:
        await validate_public_url("https://example.org/", resolver=stalled, timeout=0)
    assert error.value.code == "DNSTimeout"


@pytest.mark.parametrize(
    "cause,expected",
    [
        (ssl.SSLCertVerificationError("certificate"), "TLSCertificateError"),
        (ssl.SSLError("handshake"), "TLSError"),
        (URLSafetyError("pinned DNS changed", code="NonPublicAddress"), "NonPublicAddress"),
        (ConnectionRefusedError(), "ConnectionRefused"),
        (socket.gaierror(socket.EAI_NONAME, "no answer"), "DNSNoAddress"),
        (OSError("certificate refused"), "ConnectError"),
    ],
)
async def test_httpx_connect_error_uses_typed_causes(cause: Exception, expected: str) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        try:
            raise OSError("nested transport failure") from cause
        except OSError as wrapper:
            raise httpx.ConnectError("connection failed") from wrapper

    retry = expected in {"ConnectError", "ConnectionRefused"}
    async with SiteClient(
        ScanConfig(request_delay_seconds=0, transient_retry_limit=1),
        transport=httpx.MockTransport(handler),
    ) as client:
        result = await client.get("https://example.org/")
    assert result.error and result.error.partition(":")[0] == expected
    assert len(result.attempts) == (2 if retry else 1)


@pytest.mark.asyncio
async def test_redirect_target_is_validated_before_request() -> None:
    requests: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(str(request.url))
        return httpx.Response(
            302,
            headers={"location": "http://127.0.0.1/admin"},
            request=request,
        )

    async with SiteClient(
        ScanConfig(request_delay_seconds=0),
        transport=httpx.MockTransport(handler),
    ) as client:
        result = await client.get("https://example.org/start")

    assert requests == ["https://example.org/start"]
    assert result.error is not None
    assert "127.0.0.1" in result.error
    assert len(client.records) == 1
    assert client.records[0].status_code == 302


@pytest.mark.asyncio
async def test_conditional_validator_is_not_forwarded_through_redirect() -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if request.url.path == "/start":
            return httpx.Response(302, headers={"location": "/final"}, request=request)
        return httpx.Response(200, request=request)

    async with SiteClient(
        ScanConfig(request_delay_seconds=0),
        transport=httpx.MockTransport(handler),
    ) as client:
        await client.get(
            "https://example.org/start",
            conditional_headers={"If-None-Match": '"opaque-validator"'},
        )

    assert requests[0].headers["if-none-match"] == '"opaque-validator"'
    assert "if-none-match" not in requests[1].headers


@pytest.mark.asyncio
async def test_conditional_request_accepts_only_bounded_validator_headers() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise AssertionError(f"invalid header reached transport: {request.headers}")

    async with SiteClient(
        ScanConfig(request_delay_seconds=0),
        transport=httpx.MockTransport(handler),
    ) as client:
        with pytest.raises(ValueError, match="not allowed"):
            await client.get(
                "https://example.org/",
                conditional_headers={"Authorization": "secret"},
            )
        with pytest.raises(ValueError, match="control characters"):
            await client.get(
                "https://example.org/",
                conditional_headers={"If-None-Match": "value\nleak"},
            )

    assert client.records == []


@pytest.mark.asyncio
async def test_public_redirect_preserves_bounded_evidence() -> None:
    long_header = "a" * (MAX_STORED_HEADER_CHARS + 100)

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/start":
            return httpx.Response(
                302,
                headers=[
                    ("location", "/final"),
                    ("set-cookie", "__cf_bm=redirect-secret; Secure; HttpOnly"),
                ],
                request=request,
            )
        return httpx.Response(
            200,
            headers=[
                ("content-language", "en"),
                ("server-timing", long_header),
                ("x-ignored", "not stored"),
                ("cf-mitigated", "challenge"),
                ("x-iinfo", "example"),
                ("set-cookie", "BIGipServerPool=final-secret; Secure"),
                ("set-cookie", "ordinary_session=also-secret; Secure"),
            ],
            text="ok",
            extensions={"http_version": b"HTTP/2"},
            request=request,
        )

    async with SiteClient(
        ScanConfig(request_delay_seconds=0),
        transport=httpx.MockTransport(handler),
    ) as client:
        result = await client.get("https://example.org/start")

    assert result.error is None
    assert result.final_url == "https://example.org/final"
    assert result.http_version == "HTTP/2"
    assert result.headers["content-language"] == "en"
    assert len(result.headers["server-timing"]) == MAX_STORED_HEADER_CHARS
    assert result.headers["cf-mitigated"] == "challenge"
    assert result.headers["x-iinfo"] == "example"
    assert "x-ignored" not in result.headers
    assert "set-cookie" not in result.headers
    assert result.cookie_names == ("__cf_bm", "BIGipServerPool", "ordinary_session")
    assert "redirect-secret" not in repr(result)
    assert "final-secret" not in repr(result)
    assert [record.requested_url for record in client.records] == [
        "https://example.org/start",
        "https://example.org/final",
    ]
    assert [record.status_code for record in client.records] == [302, 200]
    assert result.evidence is client.records[-1]


@pytest.mark.asyncio
async def test_cookie_name_limit_applies_across_redirects() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/start":
            headers = [("location", "/final")]
            headers.extend(("set-cookie", f"c{index:03}=secret") for index in range(40))
            return httpx.Response(302, headers=headers, request=request)
        headers = [("set-cookie", f"c{index:03}=secret") for index in range(40, 80)]
        return httpx.Response(200, headers=headers, request=request)

    async with SiteClient(
        ScanConfig(request_delay_seconds=0),
        transport=httpx.MockTransport(handler),
    ) as client:
        result = await client.get("https://example.org/start")

    assert len(result.cookie_names) == MAX_COOKIE_NAMES
    assert result.cookie_names == tuple(f"c{index:03}" for index in range(MAX_COOKIE_NAMES))


@pytest.mark.asyncio
async def test_redirects_consume_request_budget_per_http_attempt() -> None:
    requests: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request.url.path)
        step = int(request.url.path.removeprefix("/step/"))
        return httpx.Response(
            302,
            headers={"location": f"/step/{step + 1}"},
            request=request,
        )

    async with SiteClient(
        ScanConfig(request_budget=2, request_delay_seconds=0, max_redirects=5),
        transport=httpx.MockTransport(handler),
    ) as client:
        result = await client.get("https://example.org/step/0")
        assert result.error == "RequestBudgetExceeded: no request left to follow redirect"
        assert result.attempts == tuple(client.records)
        with pytest.raises(RequestBudgetExceeded, match="request budget of 2 exhausted"):
            await client.get("https://example.org/step/2")

    assert requests == ["/step/0", "/step/1"]
    assert len(client.records) == 2
    assert [record.status_code for record in client.records] == [302, 302]


@pytest.mark.asyncio
async def test_max_redirects_records_each_attempt_but_stops_before_next() -> None:
    requests: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request.url.path)
        return httpx.Response(302, headers={"location": "/again"}, request=request)

    async with SiteClient(
        ScanConfig(request_budget=5, request_delay_seconds=0, max_redirects=1),
        transport=httpx.MockTransport(handler),
    ) as client:
        result = await client.get("https://example.org/start")

    assert requests == ["/start", "/again"]
    assert len(client.records) == 2
    assert result.status_code == 302
    assert result.error == "TooManyRedirects: exceeded 1 redirects"
