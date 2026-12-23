"""Verified header fragments are not complete page observations."""

import base64
import hashlib
import json
from importlib import import_module
from pathlib import Path
from typing import Any

import pytest

ROOT = "https://example.org/"
META = '<meta name="bingbot" content="noarchive, private-token">'


@pytest.fixture
def replay(monkeypatch: pytest.MonkeyPatch) -> Any:
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1]))
    return import_module("scripts.replay_static_pilot")


def receipt(text: str) -> dict[str, Any]:
    return dict(
        url=ROOT,
        at="2026-12-18T00:00:00Z",
        status=200,
        error=None,
        truncated=True,
        text=text,
        sha256=hashlib.sha256(text.encode()).hexdigest(),
        headers={"content-type": "text/html; charset=utf-8"},
        cookie_names=[],
        robots_tags=[],
    )


async def test_complete_head_of_truncated_homepage_is_presence_only(replay: Any) -> None:
    body = (
        '<html><head><script>const t="</head>";</script>'
        '<link rel="alternate" type="application/rss+xml" href="/feed?private">'
        '<link rel="canonical" href="/"><meta name="robots" content="max-image-preview:large">'
        + META
        + '</head><body><meta property="og:title" content="fake">'
    )
    row = receipt(body)
    row.update(text="", body_b64=base64.b64encode(body.encode()).decode())
    signals = await replay.partial_head(row)
    assert signals == {
        "canonical": True,
        "feed": True,
        "directives": {"robots": ["max-image-preview:large"], "bingbot": ["noarchive"]},
    }
    assert "private" not in json.dumps(signals)
    rules = {
        **receipt("User-agent: *\nAllow: /"),
        "url": ROOT + "robots.txt",
        "truncated": False,
        "headers": {"content-type": "text/plain"},
    }
    visit = {"host": "example.org", "requests": [rules, row], "end": "home"}
    assert "partial_head" not in (await replay.analyze(visit))["home"]
    result = await replay.analyze(visit, include_partial_head=True)
    assert result["home"]["result"] == "truncated"
    assert result["home"]["partial_head"] == signals
    assert "classification" not in result["home"]


@pytest.mark.parametrize(
    "html",
    [
        "<head>" + META,
        "<head>" + META + "<script>var text='</head>';</script>",
        "<head>" + META + "<!-- </head> -->",
        "<head>" + META + "<body></head>",
        "<head><template>" + META + "</template></head>",
        "<template><head>" + META + "</head></template>",
        "<body><head>" + META + "</head>",
        "<head><title>private title</title></head>",
    ],
)
async def test_never_infer_from_a_missing_or_inert_head(replay: Any, html: str) -> None:
    assert await replay.partial_head(receipt(html)) is None


async def test_reject_unverified_and_challenged_captures(replay: Any) -> None:
    row = receipt(
        "<head><meta property='og:title' content='private'>"
        "<script type='application/ld+json'>{}</script></head>"
    )
    assert await replay.partial_head(row) == {"json_ld": True, "open_graph": True}
    with pytest.raises(ValueError, match="cannot be verified"):
        await replay.partial_head({**row, "text": row["text"] + "change"})
    for patch in (
        {"truncated": False},
        {"status": 403},
        {"headers": {**row["headers"], "cf-mitigated": "challenge"}},
    ):
        assert await replay.partial_head({**row, **patch}) is None
