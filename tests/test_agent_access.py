"""Check declarations, never call the service or submit a form."""

import hashlib
import json
from pathlib import Path

import pytest

from web_openness.agent_access import agent_access
from web_openness.client import MAX_STORED_HEADER_CHARS

ROOT = Path(__file__).resolve().parents[1]
SAVED = json.loads((ROOT / "validation/inputs-machine-followup.json").read_text())

# The earlier link trial's public excerpts omitted Markdown. These tags were checked
# separately against the corresponding complete pages, not inferred from their URLs.
MARKDOWN = {
    "socionet-agent": '<link rel="alternate" type="text/markdown" href="/en/for-ai-agents.md">',
    "gtm-directory-policy": '<link rel="alternate" type="text/markdown" href="/ai-policy.md"/>',
}
GUIDES = {
    "socionet-agent": ("/llms-full.txt",),
    "scope-html-grant": ("/llms.txt", "/llms-full.txt"),
    "gtm-directory-policy": ("/llms.txt",),
    "vike": ("/llms.txt", "/llms-full.txt"),
}
EXPECTED = {
    "tonywood-agent": ["agent_card", "mcp_descriptor"],
    "socionet-agent": [
        "agent_card",
        "ai_catalog",
        "api_catalog",
        "llms_bundle",
        "llms_guide",
        "markdown_alternate",
        "mcp_descriptor",
    ],
    "kasada-html": ["api_catalog", "auth_guide", "oauth_resource", "skills_index"],
    "scope-html-grant": ["agent_card", "llms_bundle", "llms_guide"],
    "gtm-directory-policy": ["llms_guide", "markdown_alternate"],
    "vike": ["llms_bundle", "llms_guide"],
    "research-compute-policy": ["markdown_alternate"],
}


@pytest.mark.parametrize("name", SAVED)
def test_saved_declarations_and_originals_when_available(name: str) -> None:
    row = SAVED[name]
    expected = {
        "webmcp_forms": 0,
        "webmcp_autosubmit": 0,
        "discovery": EXPECTED.get(name, []),
        "incomplete": False,
    }
    html = row["html"] + MARKDOWN.get(name, "")
    catalog = '<a href="/.well-known/ai-catalog.json">' if name == "socionet-agent" else ""
    html += catalog
    for href in GUIDES.get(name, ()):
        html += f'<a href="{href}"></a>'
    # This saved page opens eleven SVGs but closes only ten. The small parser
    # cannot decide if later HTML is active, so it must not assert absence.
    if name == "climate-rules":
        html += "<a><svg><path /></a>"
        expected["incomplete"] = True
    assert agent_access(html, {"link": row.get("link", "")}) == expected
    path = ROOT / "data/validation" / row["dir"] / f"{name}-inputs.json"
    if path.exists():
        (page,) = (
            x
            for x in json.loads(path.read_text())
            if x["status"] == 200 and x["sha256"] == row["sha256"]
        )
        assert not page["truncated"] and not page["error"]
        assert hashlib.sha256(page["text"].encode()).hexdigest() == row["sha256"]
        assert MARKDOWN.get(name, "") in page["text"]
        assert catalog in page["text"]
        for href in GUIDES.get(name, ()):
            assert f'<a href="{href}"' in page["text"]
        assert agent_access(page["text"], page["headers"]) == expected


def test_browser_forms_do_not_imply_remote_mcp_or_disclose_parameters() -> None:
    # Minimal reconstructions of GoogleChromeLabs/webmcp-tools demos:
    # https://github.com/GoogleChromeLabs/webmcp-tools/tree/main/demos/french-bistro
    # https://github.com/GoogleChromeLabs/webmcp-tools/tree/main/demos/order-tracking
    # https://developer.chrome.com/docs/ai/webmcp/declarative-api
    restaurant = '<form toolname="book_table_le_petit_bistro" tooldescription="Reserve"></form>'
    orders = (
        '<form TOOLNAME="get_order_status" tooldescription="Find" toolautosubmit method="GET">'
        '<input type="hidden" name="opaque" value="secret"></form>'
    )
    result = agent_access(restaurant + orders, {})
    assert result == {
        "webmcp_forms": 2,
        "webmcp_autosubmit": 1,
        "discovery": [],
        "incomplete": False,
    }
    assert (
        agent_access(orders.replace("toolautosubmit", 'toolautosubmit="false"'), {})[
            "webmcp_autosubmit"
        ]
        == 1
    )  # Boolean attribute: presence matters.


@pytest.mark.parametrize(
    "html",
    [
        '<form toolname="only"></form><form tooldescription="only" toolautosubmit></form>',
        '<form toolname=" " toolname="second" tooldescription="search"></form>',
        '<form><form toolname="ignored" tooldescription="nested"></form>',
        '<input toolname="search" tooldescription="search">',
        "<script>navigator.modelContext.registerTool({})</script>",
        '<a href="/article?next=/.well-known/mcp.json">a</a><a href="#/.well-known/mcp.json">',
        '<link rel="canonical" href="/.well-known/agent-card.json">',
        '<link rel="preload" href="/llms.txt">',
        '<a href="/docs/llms.txt"></a><a href="/article?next=/llms.txt"></a>',
        '<a href="/example/.well-known/skills/index.json"></a>',
        '<link rel="alternate" type="application/rss+xml" href="/doc.md">',
        '<a href="/docs/.well-known/mcp.json"></a><a href="/mcp"></a>',
        *[
            f'<{tag}><form toolname=x tooldescription=y><a href="/.well-known/mcp.json"></{tag}>'
            for tag in (
                "noscript",
                "template",
                "textarea",
                "script",
                "style",
                "iframe",
                "svg",
                "math",
            )
        ],
    ],
)
def test_no_tools_from_partial_forms_examples_or_navigation(html: str) -> None:
    assert not any(agent_access(html, {}).values())


def test_quoted_commas_scoped_headers_and_oauth_are_separate() -> None:
    headers = {
        "Link": '</a,b>; title="x, y"; rel="alternate"; type="text/markdown; charset=UTF-8",'
        '</x>; rel="api-catalog"; anchor="/elsewhere", </y>; rel=agent-skills',
        "WWW-Authenticate": 'Bearer realm="docs", resource_metadata="https://auth.example/a?k=v"',
    }
    assert agent_access("", headers) == {
        "webmcp_forms": 0,
        "webmcp_autosubmit": 0,
        "discovery": ["markdown_alternate", "oauth_resource", "skills_index"],
        "incomplete": False,
    }


@pytest.mark.parametrize(
    "hint",
    [
        "</a>; rel=preconnect;, ",
        '</a>; as="image"; rel="preload"; \t, ',
        "</a>; rel=preload, , , ",
        "</a>; nonce=; rel=preload; nopush, ",
    ],
)
def test_empty_hint_fields_do_not_hide_later_declarations(hint: str) -> None:
    link = hint + '</b,c>; title="x;, y"; rel=agent-card, </c>; rel=api-catalog; anchor="/x";'
    result = agent_access("", {"link": link})
    assert not result["incomplete"] and result["discovery"] == ["agent_card"]


@pytest.mark.parametrize(
    "link",
    [
        "</a>; rel=; as=script",
        "</a>; rel=agent-card; anchor=",
        "</a>; rel=agent-card; nonce=",
        '</a>; rel=preload; nonce="unfinished',
        "</a>; rel=preload; , , </unfinished",
        "</a>; rel=preload; , , not-a-link",
    ],
)
def test_damaged_link_fields_still_require_abstention(link: str) -> None:
    assert agent_access("", {"link": link})["incomplete"]


def test_text_encoding_blemishes_do_not_disqualify_intact_markup() -> None:
    html = (
        "<style>p > i {font-family: c\ufffdt}</style><span>a\ufffdb</span>"
        '<form toolname="q" tooldescription="Find &amp; open"></form>'
        '<link rel="agent-card" href="/card.json">'
    )
    result = agent_access(html, {})
    assert not result["incomplete"]
    assert result["webmcp_forms"] == 1 and result["discovery"] == ["agent_card"]


@pytest.mark.parametrize(
    "html",
    [
        '<form toolna\ufffde="q" tooldescription="Find"></form>',
        '<link rel="agent-card" href="/\ufffd">',
        "<script>navigator.modelCon\ufffdext.registerTool({})</script>",
        '<script type="application/json">"\ufffd"</script>',
        "<\ufffdorm toolname=q tooldescription=Find>",
        "<span>&#xfffd;</span><li\ufffdk href=/llms.txt>",
    ],
)
def test_text_exemption_cannot_mask_damaged_markup_or_script(html: str) -> None:
    assert agent_access(html, {})["incomplete"]


@pytest.mark.parametrize(
    "url", ["http://example.org/a", "https://x:test@example.org/a", "/relative", "https://["]
)
def test_bad_oauth_challenge_is_not_an_advertisement(url: str) -> None:
    header = {"www-authenticate": f'Bearer resource_metadata="{url}"'}
    result = agent_access("", header)
    assert result["discovery"] == [] and result["incomplete"]


def test_commerce_profile_does_not_assume_mcp_binding_or_payment() -> None:
    # https://ucp.dev/latest/specification/catalog/mcp/
    html = '<a href="/.well-known/ucp">Business profile</a>'
    assert agent_access(html, {})["discovery"] == ["ucp_profile"]
    header = {"www-authenticate": 'DPoP resource_metadata="https://example.org/metadata"'}
    assert agent_access("", header)["discovery"] == ["oauth_resource"]


def test_unusable_declarations_leave_incomplete_evidence() -> None:
    html = '<a href="/.well-known/mcp.json"></a>'
    for link in ('</broken>; title="unfinished', "x" * MAX_STORED_HEADER_CHARS):
        result = agent_access(html, {"link": link})
        assert result["incomplete"] and result["discovery"] == ["mcp_descriptor"]
    assert agent_access('<link rel="api-catalog" href="javascript:foo">', {})["incomplete"]
    assert agent_access("x" * 500_001, {})["incomplete"]
    assert agent_access("<![aaa]><form>", {})["incomplete"]
