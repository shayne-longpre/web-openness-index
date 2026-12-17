"""Run with pytest -qs tests/test_access_panel.py to print the offline comparison."""

import hashlib
import json
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import httpx
import pytest

from web_openness.config import ScanConfig
from web_openness.pipeline import Scanner
from web_openness.probes import HomepageProbe, MetadataProbe, RobotsProbe
from web_openness.probes.access_rules import PANEL

ROOT = Path(__file__).resolve().parents[1]
REFERENCE = json.loads((ROOT / "validation/access-panel.json").read_text())
CASES = REFERENCE["cases"]


@pytest.mark.parametrize("case", CASES, ids=[urlsplit(c["url"]).netloc for c in CASES])
async def test_access_panel(case: dict[str, Any]) -> None:
    # Always run the public excerpt. If the original is available it must agree too.
    bodies = [case["rules"]]
    saved = ROOT / "data/validation" / (case["source"] + "-inputs.json")
    if saved.is_file():
        original = json.loads(saved.read_text())[0]
        assert original["status"] == case["status"] and not original["truncated"]
        assert original["requested_url"] == str(
            httpx.URL(case["url"]).copy_with(path="/robots.txt")
        )
        assert hashlib.sha256(original["text"].encode()).hexdigest() == case["original_sha256"]
        bodies.append(original["text"])
    for body in bodies:
        if urlsplit(case["url"]).path != "/":
            from web_openness.probes.robots import parse_robots

            root = str(httpx.URL(case["url"]).copy_with(path="/"))
            policy = parse_robots(body).policy
            assert case["root_denied"] == [
                t for names in PANEL.values() for t in names if not policy.can_fetch(root, t)
            ]

        def respond(request: httpx.Request, text: str = body) -> httpx.Response:
            assert request.url.path == "/robots.txt"
            return httpx.Response(case["status"], text=text)

        scanner = Scanner(
            ScanConfig(page_mode=True, request_budget=1, request_delay_seconds=0),
            probes=(RobotsProbe(),),
            transport=httpx.MockTransport(respond),
        )
        snapshot = await scanner.scan(case["url"])
        assert snapshot.request_count == 1 and not snapshot.errors
        rules = snapshot.observations["crawler.purpose_policies"]
        signals = snapshot.observations["crawler.content_signals"]
        assert signals.value == case["signals"]
        assert signals.outcome == ("observed" if case["signals"] else "no_evidence")
        if case["denied"] is None:
            assert rules.outcome == "no_evidence" and rules.value is None
            continue
        denied = case["denied"]
        assert rules.outcome == "observed" and rules.value.keys() == PANEL.keys()
        for purpose, tokens in PANEL.items():
            excluded = [t for t in tokens if denied == "all" or t in denied]
            assert rules.value[purpose] == {
                "allowed": [t for t in tokens if t not in excluded],
                "disallowed": excluded,
                "total": len(tokens),
            }
    print(case["url"], case["why"])


def test_panel_has_expected_purposes_and_live_evidence() -> None:
    assert len({urlsplit(c["url"]).netloc for c in CASES}) == 12
    assert {k: list(names) for k, names in PANEL.items()} == REFERENCE["purposes"]
    assert len({name for group in PANEL.values() for name in group}) == 10
    labels = (ROOT / "validation/labels-2026-12-16-access-panel.json").read_bytes()
    report = json.loads((ROOT / "validation/results-2026-12-16-access-panel.json").read_text())
    assert report["labels_sha256"] == hashlib.sha256(labels).hexdigest()
    assert report["counts"] == {"match": 14, "mismatch": 1}
    (miss,) = [r for r in report["results"] if r["result"] != "match"]
    assert miss["case"] == "kasada-html"
    assert miss["actual_value"]["meta"]["robots"] == ["follow", "index"]
    assert "max-snippet:-1" in miss["actual_value"]["meta"]["googlebot"]


async def test_contradictory_signals_are_not_resolved_as_permission() -> None:
    text = (
        "# Content-Signal: ai-input=yes\nUser-agent: *\n"
        "CONTENT-SIGNAL: AI-TRAIN=Yes, use=reference, ai-input=maybe\n"
        "User-agent: GPTBot\nContent-Signal: ai-train=no, search=no # use=full\n"
    )
    scanner = Scanner(
        ScanConfig(),
        probes=(RobotsProbe(),),
        transport=httpx.MockTransport(lambda request: httpx.Response(200, text=text)),
    )
    signal = (await scanner.scan("example.org")).observations["crawler.content_signals"]
    assert signal.value == {
        "ai-input": ["unrecognized"],
        "ai-train": ["no", "yes"],
        "use": ["reference"],
        "search": ["no"],
    }


async def test_usage_preferences_are_not_fetchers_or_site_wide_bans() -> None:
    text = (
        "User-agent: *\nAllow: /\n"
        "User-agent: __usage_ai-training\nUser-agent: Google-Extended\n"
        "User-agent: Applebot-Extended\n"
        "Disallow: /articles/\nAllow: /articles/free/\n"
    )
    scanner = Scanner(
        ScanConfig(page_mode=True, request_delay_seconds=0),
        probes=(RobotsProbe(),),
        transport=httpx.MockTransport(lambda request: httpx.Response(200, text=text)),
    )
    for path, allowed in (("/articles/paid", False), ("/articles/free/test", True)):
        obs = (await scanner.scan("https://example.org" + path)).observations
        assert obs["crawler.declared_path_policies"].value["tokens"] == {
            "*": True,
            "__usage_ai-training": allowed,
            "google-extended": allowed,
            "applebot-extended": allowed,
        }
        categories = obs["crawler.bot_categories"].value
        for token in ("google-extended", "applebot-extended"):
            assert categories["tokens"][token] == "policy_token"
            assert categories["operator_purposes"][token]["kind"] == "policy_only"
            assert token in obs["crawler.ai_specific_user_agents"].value
        assert obs["crawler.purpose_policies"].value["ai_training"]["disallowed"] == []
        assert obs["crawler.content_signals"].value == {}


@pytest.mark.parametrize("truncated", [True, False])
async def test_directives_preserve_distinct_headers_and_html_scopes(truncated: bool) -> None:
    def respond(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            return httpx.Response(404)
        return httpx.Response(
            200,
            headers=[
                ("Content-Type", "text/html"),
                ("X-Robots-Tag", "googlebot: noindex, nofollow"),
                ("X-Robots-Tag", "nosnippet, max-image-preview: large"),
            ],
            text="""
        <meta name="ROBOTS" content="index, max-snippet: 0">
        <meta name="bingbot" content="none">
        <template><meta name="robots" content="noindex"></template>
        <script>let sample = '<meta name="robots" content="nofollow">'</script>
        <meta name="description" content="noindex">
        """,
        )

    scanner = Scanner(
        ScanConfig(request_delay_seconds=0, max_response_bytes=95 if truncated else 1000),
        probes=(RobotsProbe(), HomepageProbe(), MetadataProbe()),
        transport=httpx.MockTransport(respond),
    )
    snapshot = await scanner.scan("example.org")
    assert snapshot.request_count == 2
    directive = snapshot.observations["crawler.page_directives"]
    if truncated:
        assert directive.outcome == "error" and directive.value is None
    else:
        assert directive.value == {
            "header": {
                "robots": ["max-image-preview:large", "nosnippet"],
                "googlebot": ["nofollow", "noindex"],
            },
            "meta": {"robots": ["index", "max-snippet:0"], "bingbot": ["none"]},
        }
