"""Offline checks for transport-complete responses that are not necessarily homepages."""

import hashlib
from importlib import import_module
from pathlib import Path
from typing import Any

import pytest


@pytest.fixture
def quality(monkeypatch: pytest.MonkeyPatch) -> Any:
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1]))
    return import_module("scripts.page_quality").page_quality


def receipt(text: str) -> dict[str, Any]:
    return dict(
        url="https://example.org/",
        at="2026-12-18T00:00:00Z",
        status=200,
        error=None,
        truncated=False,
        text=text,
        sha256=hashlib.sha256(text.encode()).hexdigest(),
        headers={"content-type": "text/html"},
        cookie_names=[],
        robots_tags=[],
    )


@pytest.mark.parametrize(
    ("body", "label"),
    [
        ("Success", "bare_acknowledgment"),
        ("<p>Success</p>", "sparse"),
        (
            "<script type='text/javascript'>location.href='https://example.org/';</script>",
            "client_redirect",
        ),
        ('<meta http-equiv="REFRESH" content="0;URL=/portal/home">', "client_redirect"),
        ('<meta http-equiv="refresh" content="300">', "sparse"),
        ("<script>if (user) window.location = '/account';</script>", "script_shell"),
        ("<script>const x = \"location.href='/account'\";</script>", "script_shell"),
        ("<script src='/app.js'></script><div id='app'></div>", "script_shell"),
        ("<template><script>location.href='/'</script></template>", "sparse"),
        ("<script type='application/ld+json'>{}</script>", "sparse"),
        ("<script></script>", "sparse"),
        ("<title>" + "x" * 80 + "</title><noscript>Enable JavaScript</noscript>", "sparse"),
        ("<div hidden>" + "x" * 80 + "</div><script src='/app.js'></script>", "unknown"),
        ("<svg><g><path></svg><p>" + "a" * 50 + "</p>", "static_text"),
        ("<svg><svg><path></svg><text>" + "a" * 50 + "</text></svg>", "sparse"),
        ("<div hidden><svg><path></svg>" + "a" * 50 + "</div>", "unknown"),
        ("<svg><g><path>" + "a" * 50, "unknown"),
        ("<script>unfinished", "unknown"),
        ("<p>" + "字" * 49 + " !</p>", "sparse"),
        ("<p>" + "字" * 50 + "</p><script>location.href='/'</script>", "static_text"),
    ],
)
async def test_source_only(quality: Any, body: str, label: str) -> None:
    assert await quality(receipt(body)) == label


async def test_only_verified_complete_page_receipts(quality: Any) -> None:
    row = receipt("<p>" + "private " * 50 + "</p>")
    with pytest.raises(ValueError, match="cannot be verified"):
        await quality({**row, "text": "changed"})
    for update in (
        {"status": 403},
        {"truncated": True},
        {"url": row["url"] + "robots.txt"},
        {"headers": {**row["headers"], "cf-mitigated": "challenge"}},
    ):
        assert await quality({**row, **update}) == "unknown"
