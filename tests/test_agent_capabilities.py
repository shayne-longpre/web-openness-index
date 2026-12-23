"""Passive WebMCP checks: declarations, registrations and manifest links stay distinct."""

import gzip
import hashlib
import json
from pathlib import Path

import pytest

from web_openness.agent_capabilities import agent_capabilities, tool_capabilities


def test_chrome_documentation_examples() -> None:
    # https://developer.chrome.com/docs/ai/webmcp/declarative-api
    html = """
    <form toolname="createSupportRequest" tooldescription="Submits a request for support.">
        <input type="hidden" name="private" value="opaque">
    </form>
    <form toolautosubmit toolname="search_tool" tooldescription="Search the web"></form>
    """
    assert agent_capabilities(html, {}) == {
        "discovery": [],
        "incomplete": False,
        "html_incomplete": False,
        "webmcp_forms": 2,
        "webmcp_autosubmit": 1,
        "form_capabilities": {"action": 1, "search": 1},
        "webmcp_reference": False,
    }
    # https://developer.chrome.com/docs/ai/webmcp/imperative-api
    assert tool_capabilities(["get_order_status", "getWeather", "toggle_layer", "book_flight"]) == {
        "read": 2,
        "action": 2,
    }


def test_example_code_and_invalid_forms_are_not_tools() -> None:
    form = "<form toolname=askAssistant tooldescription=Question></form>"
    html = (
        f"<template>{form}</template><textarea>{form}</textarea><!--{form}-->"
        f"<script>const sample = '{form}'</script><form>{form}</form>"
        '<form toolname="" toolname=submit tooldescription=Do></form>'
        '<form toolname="read_news"></form><form tooldescription="search"></form>'
        '<form role="search" action="/search"><input type=search></form>'
        '<a href="/mcp?continue=/.well-known/webmcp.json">example</a>'
    )
    result = agent_capabilities(html, {})
    assert not any(result.values())


def test_manifest_link_does_not_imply_a_tool_or_remote_server() -> None:
    # Service links saved from www.cloudflare.com, 2026-11-28 (test_machine_discovery).
    link = (
        '<https://www.cloudflare.com/.well-known/webmcp.json>; rel="service-desc", '
        '<https://www.cloudflare.com/llms.txt>; rel="service-doc"'
    )
    result = agent_capabilities("", {"Link": link})
    assert result["discovery"] == ["llms_guide", "webmcp_manifest"]
    assert result["form_capabilities"] == {}
    html = '<link rel="webmcp-manifest" href="/tools"><a href="/.well-known/mcp.json">'
    result = agent_capabilities(html, {})
    assert result["discovery"] == ["mcp_descriptor", "webmcp_manifest"]


@pytest.mark.parametrize(
    "name",
    [
        "unreadCount",
        "research",
        "order_status",
        "askAndPay",
        "get_or_create",
        "search-then-book",
        "fetchDeleteAccount",
        "tool.ask",
        "find:private",
        "検索",
        "read_" + "x" * 128,
    ],
)
def test_do_not_guess_from_substrings_or_ambiguous_names(name: str) -> None:
    assert tool_capabilities([name]) == {"unknown": 1}


def test_repeated_names_are_declarations_and_unknowns_are_not_silence() -> None:
    assert tool_capabilities(["ask_AI", "ask_AI", "SEARCHDocs", "lookup-record", "Q"]) == {
        "ask": 2,
        "search": 2,
        "unknown": 1,
    }
    result = agent_capabilities(
        '<form toolname="xyz" tooldescription="Read data, submit order, ask a question"></form>',
        {},
    )
    assert result["form_capabilities"] == {"unknown": 1}


def test_pilot_limit_keeps_positive_evidence_and_marks_incomplete_scans() -> None:
    form = '<form toolname="Ask assistant" tooldescription="Question"></form>'
    result = agent_capabilities(" " * 1_520_000 + form + " " * 2_500_000 + form, {})
    assert result["incomplete"] and result["form_capabilities"] == {"ask": 1}
    assert agent_capabilities("<![bad]>" + form, {})["incomplete"]


def test_commerce_site_search_is_not_a_purchase_or_a_generic_form() -> None:
    # Reduced from the 2026-12-19 www.muziker.hu capture. No form interactions.
    html = (
        '<form role="search" action="/search" toolname="submit-site-search" '
        'tooldescription="Search this shop by phrase."></form>'
    )
    assert agent_capabilities(html, {})["form_capabilities"] == {"search": 1}
    assert tool_capabilities(["runCatalogSearch", "submitSearch", "saveSearch"]) == {
        "search": 2,
        "unknown": 1,
    }
    assert tool_capabilities(["submitPaymentAndSearch", "runDeleteSearch"]) == {"unknown": 2}


@pytest.mark.parametrize(
    "code",
    [
        # Reduced Shopify adapter feature check from redtape.com and other CrUX captures.
        'typeof (o.modelContext || r.navigator?.modelContext)?.registerTool == "function"',
        "document.modelContext.registerTool({name: 'getWeather'})",
        "navigator.modelContext.provideContext({tools: []})",
    ],
)
def test_inline_api_reference_is_not_a_registered_tool(code: str) -> None:
    result = agent_capabilities(f'<script type="module">{code}</script>', {})
    assert result["webmcp_reference"]
    assert not result["webmcp_forms"] and not result["form_capabilities"]


@pytest.mark.parametrize(
    "html",
    [
        "<pre>document.modelContext.registerTool</pre>",
        "<script type=application/ld+json>document.modelContext.registerTool</script>",
        "<script src=/other.js>document.modelContext.registerTool</script>",
        "<template><script>document.modelContext.registerTool</script></template>",
        "<script>obj.registerTool()</script><script>obj.modelContext</script>",
        "<script>obj.modelContext.registerToolbox()</script>",
        "<script>obj.modelContextMenu.registerTool()</script>",
    ],
)
def test_unrelated_or_inert_markup_does_not_count_as_an_inline_reference(html: str) -> None:
    assert not agent_capabilities(html, {})["webmcp_reference"]


@pytest.mark.parametrize(
    "host, digest, form, reference",
    [
        (
            "www.muziker.hu",
            "a941ddb10106e8c4c3eba5c94b98b19f7b8c2cf2955a52261c10e4efec7488cc",
            {"search": 1},
            False,
        ),
        (
            "redtape.com",
            "75530f9c80af812ee0b8ed8446aed5046592f936012b5f4ef8cb30bc38643fa3",
            {},
            True,
        ),
    ],
)
def test_retained_form_and_adapter_when_available(
    host: str, digest: str, form: dict[str, int], reference: bool
) -> None:
    directory = Path(__file__).resolve().parents[1] / "data/validation/crux-wave-1"
    path = directory / f"{host}.json.gz"
    if not path.exists():
        pytest.skip("private Chrome sample not available")
    with gzip.open(path) as stream:
        page = json.load(stream)["visits"][-1]["requests"][-1]
    assert page["status"] == 200 and not page["truncated"] and not page["error"]
    assert hashlib.sha256(page["text"].encode()).hexdigest() == digest
    result = agent_capabilities(page["text"], page["headers"])
    assert result["form_capabilities"] == form
    assert result["webmcp_reference"] is reference
