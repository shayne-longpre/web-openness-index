"""Scanner-level checks, including the observed login redirect without credentials."""

import json
from pathlib import Path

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
        (True, '<a href="#login">Sign in</a> to continue <b>reading</b>.', True, True),
        (True, "You need not <strong>sign in to continue reading</strong>.", True, None),
        (True, "Sign in to read this article later, or read it now for free.", True, None),
        (True, 'Sign in <span amp-access="granted">only</span>to continue reading.', True, None),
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
    "host,fixture,notice",
    [
        (
            "practice.expandtesting.com",
            "catalog-demo/practice-gate",
            '<div role="alert"><b>You must login to view the secure area!</b>'
            "<button></button></div>",
        ),
        (
            "the-internet.herokuapp.com",
            "catalog-login/demo-login",
            '<div data-alert>You must login to view the secure area!<a href="#">&times;</a></div>',
        ),
    ],
)
async def test_saved_login_forms_need_a_complete_notice(
    host: str, fixture: str, notice: str
) -> None:
    # Public reductions of two labeled redirects, plus original bodies when retained.
    path = Path(__file__).resolve().parents[1] / "data/validation" / (fixture + "-inputs.json")
    bodies = [notice + '<form><input type="password"></form>']
    if path.is_file():
        page = json.loads(path.read_text())[-1]
        assert page["final_url"] == f"https://{host}/login"
        bodies.append(page["text"])

    for body in bodies:

        def respond(request: httpx.Request, html: str = body) -> httpx.Response:
            if request.url.path == "/robots.txt":
                return httpx.Response(404)
            if request.url.path == "/secure":
                return httpx.Response(302, headers={"Location": "/login"})
            assert request.url.path == "/login"
            return httpx.Response(200, html=html)

        for limit, outcome in ((12, "error"), (1_000_000, "observed")):
            scan = await Scanner(
                ScanConfig(page_mode=True, request_delay_seconds=0, max_response_bytes=limit),
                probes=(RobotsProbe(), HomepageProbe(), ResponseProbe()),
                transport=httpx.MockTransport(respond),
            ).scan(f"https://{host}/secure")
            login = scan.observations["human.login_required"]
            assert login.outcome == outcome
            assert login.value is (True if outcome == "observed" else None)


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
