"""The shortlist changes neither request volume nor what the snapshot claims."""

import json
from pathlib import Path
from typing import Any

import httpx
import pytest

from web_openness.config import ScanConfig
from web_openness.pipeline import Scanner
from web_openness.probes import HomepageProbe, MetadataProbe, RobotsProbe
from web_openness.site_profile import page_profile

HTML = """
<html lang="fr"><head>
<script type="application/ld+json">{"@type":"DiscussionForumPosting"}</script>
</head><body><p>{}</p>
<video><source src="video.mp4"></video><audio controls></audio>
<img alt="Moon landing" src="moon.png">
<a rel="bookmark" href="/private/story">Private</a>
<a rel="bookmark" href="/read/story">Story</a>
<a rel="bookmark" href="/read/story">Duplicate</a>
</body></html>""".replace("{}", "A" * 200)


async def scan(tmp_path: Path, response: httpx.Response, *, limit: int = 5000) -> dict[str, Any]:
    seen = []

    def serve(request: httpx.Request) -> httpx.Response:
        seen.append(request.url.path)
        if request.url.path == "/robots.txt":
            return httpx.Response(200, text="User-agent: *\nDisallow: /private")
        return response

    snap = await Scanner(
        ScanConfig(
            study_dir=tmp_path,
            study_pages=3,
            request_delay_seconds=0,
            request_budget=2,
            transient_retry_limit=0,
            politeness_db_path=None,
            max_response_bytes=limit,
        ),
        probes=(RobotsProbe(), HomepageProbe(), MetadataProbe()),
        transport=httpx.MockTransport(serve),
    ).scan("example.org")
    assert seen == ["/robots.txt", "/"]
    assert "/private/story" not in snap.model_dump_json()
    raw = (tmp_path / f"{snap.run_id}.jsonl").read_text()
    assert "A" * 200 not in raw
    row: dict[str, Any] = json.loads(raw)
    assert row["run_id"] == snap.run_id and row["host"] == "example.org"
    return row


async def test_no_new_requests_and_no_replacement_of_excluded_candidates(tmp_path: Path) -> None:
    row = await scan(tmp_path, httpx.Response(200, html=HTML))
    assert row["status"] == "selected" and row["eligible"] == 2 and row["probability"] == 1
    assert {p["url"]: p["allowed_at_selection"] for p in row["pages"]} == {
        "https://example.org/private/story": False,
        "https://example.org/read/story": True,
    }
    assert row["profile"] == {
        "format": ["audio", "image", "text", "video"],
        "language": "fr",
        "schema_hint": ["forum"],
    }


@pytest.mark.parametrize("mode", ["challenge", "truncated", "error", "nofollow"])
async def test_unavailable_never_becomes_no_candidates(tmp_path: Path, mode: str) -> None:
    headers = {"challenge": {"cf-mitigated": "challenge"}, "nofollow": {"X-Robots-Tag": "none"}}
    response = httpx.Response(403 if mode == "error" else 200, html=HTML, headers=headers.get(mode))
    row = await scan(tmp_path, response, limit=150 if mode == "truncated" else 5000)
    assert row["status"] == ("no_follow" if mode == "nofollow" else "unavailable")
    assert not row["pages"] and row["probability"] is None
    assert bool(row["profile"]) == (mode == "nofollow")


def test_no_script_template_hidden_pixel_or_logo_as_editorial_media() -> None:
    markup = """
    <template><audio controls></audio><pre>sample</pre></template>
    <img alt="Site logo" src="/logo"><img width="1" alt="Track" src="/event">
    <div hidden><video controls></video></div>
    <picture><source src="clip.mp4"></picture>
    <script>let article="<p>stuff</p>"</script>"""
    assert page_profile(markup, {}) == {"format": [], "schema_hint": [], "language": None}
    assert page_profile(None, {}) is None
