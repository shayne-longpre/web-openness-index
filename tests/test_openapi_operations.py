"""Only declared OpenAPI paths; never send an operation, callback or reference request."""

import json

import httpx
import pytest

from web_openness.config import ScanConfig
from web_openness.models import Observation
from web_openness.pipeline import Scanner
from web_openness.probes import HomepageProbe, MetadataProbe, OpenAPIProbe, RobotsProbe

INFO = {"title": "Public description", "version": "1"}
NONE = {"scheme_required": 0, "anonymous_option": 0, "empty": 0, "unspecified": 0}


async def scan(body: bytes | None) -> Observation:
    calls = []

    def respond(request: httpx.Request) -> httpx.Response:
        calls.append((request.method, str(request.url)))
        if request.url.path == "/robots.txt":
            return httpx.Response(200, text="User-agent: *\nAllow: /")
        if request.url.path == "/":
            link = '<a href="/openapi.json">API</a>' if body is not None else ""
            return httpx.Response(200, html=f"<html>{link}</html>")
        assert request.url.path == "/openapi.json"
        return httpx.Response(200, content=body, headers={"content-type": "application/json"})

    result = await Scanner(
        ScanConfig(request_delay_seconds=0, request_budget=5),
        probes=(RobotsProbe(), HomepageProbe(), MetadataProbe(), OpenAPIProbe()),
        transport=httpx.MockTransport(respond),
    ).scan("https://example.org/")
    paths = ["/robots.txt", "/"] + (["/openapi.json"] if body is not None else [])
    assert calls == [("GET", "https://example.org" + p) for p in paths]
    assert not result.errors
    return result.observations["agent.api_operations"]


@pytest.mark.parametrize(
    "fields",
    [
        b'"paths":{"/":{"get":{"security":[],"security":[{"key":[]}]}}}',
        b'"paths":{"/":{"get":{}},"/":{"post":{}}}',
        b'"paths":{"/":{"get":{}}},"x-test":NaN',
        b'"paths":{"/":{"get":{}}},"swagger":"2.0"',
    ],
)
async def test_conflicting_or_invalid_json_never_yields_operation_counts(fields: bytes) -> None:
    body = b'{"openapi":"3.1.0","info":{"title":"API","version":"1"},' + fields + b"}"
    obs = await scan(body)
    assert obs.outcome == "error" and obs.value is None


async def test_do_not_guess_at_future_operation_or_security_semantics() -> None:
    spec = {"openapi": "3.9.0", "info": INFO, "paths": {"/": {"get": {}}}}
    assert (await scan(json.dumps(spec).encode())).outcome == "error"


async def test_extra_http_methods_are_distinct_tokens() -> None:
    ops: dict[str, dict[str, object]] = {"GET": {}, "with space": {}, "COPY": {}}
    spec = {"openapi": "3.2.0", "info": INFO, "paths": {"/": {"additionalOperations": ops}}}
    assert (await scan(json.dumps(spec).encode())).value == {
        "get_head": NONE,
        "post_put_patch_delete": NONE,
        "other": {**NONE, "unspecified": 1},
        "incomplete": True,
    }


async def test_security_overrides_paths_not_callbacks_or_component_examples() -> None:
    spec = {
        "openapi": "3.2.0",
        "info": INFO,
        "security": [{"Key": [], "Basic": []}, {"OAuth": ["read"]}],
        "webhooks": {"example": {"post": {}}},
        "paths": {
            "/private": {
                "get": {"operationId": "never-store-this", "callbacks": {"example": {}}},
                "head": {"security": []},
                "query": {},
                "options": {},
                "trace": {},
                "additionalOperations": {"COPY": {"security": [{}]}},
                "parameters": [],
                "x-extension": {"post": {}},
            },
            "/write": {
                "post": {"security": [{"Key": []}, {}]},
                "put": {},
                "patch": {},
                "delete": {},
            },
        },
    }
    assert (await scan(json.dumps(spec).encode())).value == {
        "get_head": {**NONE, "scheme_required": 1, "empty": 1},
        "post_put_patch_delete": {**NONE, "anonymous_option": 1, "scheme_required": 3},
        "other": {**NONE, "scheme_required": 3, "anonymous_option": 1},
        "incomplete": False,
    }


async def test_missing_security_is_not_a_grant_and_references_are_never_followed() -> None:
    paths = {
        "/unknown": {"get": {"responses": {"200": {"description": "ok"}}}},
        "/other": {"$ref": "https://other.example.com/example"},
        "/missing": {"post": {"security": [{"bad": "token"}]}},
    }
    spec = {"swagger": "2.0", "info": INFO, "paths": paths}
    assert (await scan(json.dumps(spec).encode())).value == {
        "get_head": {**NONE, "unspecified": 1},
        "post_put_patch_delete": NONE,
        "other": NONE,
        "incomplete": True,
    }


@pytest.mark.parametrize(
    "item",
    [
        {"get": {"security": None}},
        {"get": {"security": [{"bad": "token"}]}},
        {"get": {"security": [{"bad": [123]}]}},
        {"$ref": "#/components/pathItems/another"},
        {"GET": {}},
        {"get": False},
        {"get": {"$ref": "https://example.org/elsewhere"}},
    ],
)
async def test_unreadable_only_path_is_not_zero(item: object) -> None:
    body = json.dumps({"openapi": "3.1.0", "info": INFO, "paths": {"/": item}}).encode()
    observed = await scan(body)
    assert observed.outcome == "error" and observed.value is None


async def test_no_advertisement_parse_failure_and_empty_paths_are_different() -> None:
    assert (await scan(None)).outcome == "skipped"
    assert (await scan(b'{"openapi": "3.1.0",')).outcome == "error"
    spec = {"openapi": "3.1.0", "info": INFO, "components": {}}
    assert (await scan(json.dumps(spec).encode())).value == {
        "get_head": NONE,
        "post_put_patch_delete": NONE,
        "other": NONE,
        "incomplete": False,
    }
