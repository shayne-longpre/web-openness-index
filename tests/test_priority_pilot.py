"""Scanner-level checks, including the observed login redirect without credentials."""

import httpx
import pytest

from web_openness.config import ScanConfig
from web_openness.pipeline import Scanner
from web_openness.probes import (
    HomepageProbe,
    MetadataProbe,
    OpenAPIProbe,
    ResponseProbe,
    RobotsProbe,
)


@pytest.mark.parametrize(
    "password,notice,redirect,expected",
    [
        (True, "You must login to view the secure area!", True, True),
        (False, "You must login to view the secure area!", True, None),
        (True, "Log in to comment", True, None),
        (True, "You must login to view the secure area!", False, None),
        (True, "<template>You must login to view the secure area!</template>", True, None),
        (True, "<blockquote>Sign in to read this article</blockquote>", True, None),
        (True, "<span hidden>Sign in to read this article</span>", True, None),
        (True, '<div amp-access="anon">Log in to continue reading</div>', True, None),
        (
            False,
            'Sign in to read this article<form hidden><input type="password"></form>',
            True,
            None,
        ),
        (
            False,
            'Sign in to read this article<form><input type="password" hidden></form>',
            True,
            None,
        ),
    ],
)
async def test_logged_out_redirect(
    password: bool, notice: str, redirect: bool, expected: bool | None
) -> None:
    requests = []

    def respond(request: httpx.Request) -> httpx.Response:
        requests.append(request.url.path)
        if request.url.path == "/robots.txt":
            return httpx.Response(200, text="User-agent: *\nAllow: /")
        if redirect and request.url.path == "/secure":
            return httpx.Response(302, headers={"Location": "/login"})
        return httpx.Response(
            200,
            headers={"content-type": "text/html"},
            text=f"<p>{notice}</p>" + ('<form><input type="password"></form>' if password else ""),
        )

    scan = await Scanner(
        ScanConfig(page_mode=True, request_delay_seconds=0),
        probes=(RobotsProbe(), HomepageProbe(), ResponseProbe()),
        transport=httpx.MockTransport(respond),
    ).scan("https://example.org/secure")
    assert requests == ["/robots.txt", "/secure", *(["/login"] if redirect else [])]
    assert scan.observations["human.login_required"].value is expected


@pytest.mark.parametrize(
    "status,body,expected",
    [
        (
            200,
            '{"openapi":"3.1.0","info":{"title":"Data","version":"1"},"paths":{"/query":{}}}',
            "observed",
        ),
        (200, '{"swagger":"2.0","info":{"title":"Data","version":"1"},"paths":{}}', "observed"),
        (200, '{"openapi":"yes","info":{"title":"Data","version":"1"},"paths":{}}', "no_evidence"),
        (200, "<title>Swagger UI</title>", "no_evidence"),
        (200, "openapi: 3.1.0", "error"),
        (404, "", "no_evidence"),
        (429, "", "error"),
    ],
)
async def test_reads_one_advertised_description_not_an_operation(
    status: int, body: str, expected: str
) -> None:
    requests = []

    def respond(request: httpx.Request) -> httpx.Response:
        requests.append(str(request.url))
        if request.url.path == "/robots.txt":
            return httpx.Response(200, text="User-agent: *\nAllow: /")
        if request.url.path == "/":
            return httpx.Response(
                200,
                headers={"content-type": "text/html"},
                text='<a href="/swagger-ui">Docs</a><a href="/openapi?f=json">OpenAPI Document</a>',
            )
        assert request.url.path == "/openapi" and request.url.query == b"f=json"
        return httpx.Response(status, content=body)

    scan = await Scanner(
        ScanConfig(request_budget=3, request_delay_seconds=0, transient_retry_limit=0),
        probes=(RobotsProbe(), HomepageProbe(), MetadataProbe(), OpenAPIProbe()),
        transport=httpx.MockTransport(respond),
    ).scan("https://example.org/")
    result = scan.observations["agent.openapi"]
    assert len(requests) == 3
    assert result.outcome.value == expected
    if expected == "observed":
        assert result.value == ["https://example.org/openapi?f=json"]
