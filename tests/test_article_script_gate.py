"""A source prediction never authorizes a speculative script fetch."""

import hashlib
import importlib
import json
from pathlib import Path
from types import ModuleType
from unittest.mock import AsyncMock

import httpx
import pytest

from web_openness.browser_policy import BrowserPolicy
from web_openness.config import ScanConfig
from web_openness.pipeline import Scanner
from web_openness.probes import BrowserProbe, HomepageProbe, RobotsProbe

ROOT = Path(__file__).resolve().parents[1]
LABEL = ROOT / "validation/labels-2026-12-01-mchorse-article.json"
URL = "https://publication.example.org/post/"
BODY = "<article><p>The authored <em>explanation</em> remains.</p></article>"
PHRASES = [{"id": "p", "short_phrase": "authored explanation", "direct": True}]


@pytest.fixture
def pilot(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    monkeypatch.syspath_prepend(str(ROOT / "scripts"))
    return importlib.import_module("capture_article_prose")


def test_gate_matches_only_declared_executable_script_and_eligible_article(
    pilot: ModuleType,
) -> None:
    tag = '<script src="/vendor/nutshell.min.js"></script>'
    check = pilot.declared_script_gate
    assert check(BODY + tag, URL, PHRASES, "nutshell") == (
        "https://publication.example.org/vendor/nutshell.min.js",
        "eligible",
    )
    for html in (
        BODY,
        BODY + '<script src="https://cdn.example/nutshell.js"></script>',
        BODY + tag + '<script src="/other/nutshell.js"></script>',
        BODY + "<template>" + tag + "</template>",
        BODY + "<noscript>" + tag + "</noscript>",
        BODY + '<script type="application/json" src="/nutshell.js"></script>',
        BODY + '<base href="https://elsewhere.example/">' + tag,
        BODY + BODY + tag,
        BODY.replace("article", "main") + tag,
        BODY.replace("authored", "unrelated") + tag,
        "<article><p>Only static prose<script>authored explanation</script></p></article>" + tag,
    ):
        assert check(html, URL, PHRASES, "nutshell")[0] is None


async def test_third_party_dependency_skips_before_browser_and_preserves_unknown(
    pilot: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    design_path = tmp_path / "design.json"
    design_path.write_text(
        json.dumps(
            {
                "case": "local-test",
                "url": URL,
                "passages": PHRASES,
                "protocol": {
                    "browser_same_origin_paths": ["/post/"],
                    "browser_max_requests": 4,
                    "require_declared_script": "nutshell",
                },
            }
        )
    )

    def origin(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            return httpx.Response(200, text="User-agent: *\nAllow: /")
        assert str(request.url) == URL
        return httpx.Response(
            200,
            headers={"content-type": "text/html"},
            text=BODY + '<script src="https://cdn.example/nutshell.js"></script>',
        )

    async def no_network_capture(
        targets: list[dict[str, str]],
        output: Path,
        *,
        browser_pair: bool,
        browser_max_requests: int,
    ) -> None:
        assert browser_pair and len(targets) == 1
        worker = AsyncMock()
        # Use the same probe chain as a real browser pair, entirely under a mock transport.
        scan = Scanner(
            ScanConfig(
                page_mode=True,
                request_budget=2,
                request_delay_seconds=0,
                browser_policy=BrowserPolicy(
                    enabled=True, max_requests=browser_max_requests, max_third_party_requests=0
                ),
            ),
            probes=(RobotsProbe(), HomepageProbe(), BrowserProbe()),
            transport=httpx.MockTransport(origin),
            browser_worker=worker,
        )
        snapshot = await scan.scan(targets[0]["url"])
        assert snapshot.request_count == 2
        worker.render.assert_not_awaited()
        measurement = snapshot.observations["crawler.browser_http_difference"]
        assert measurement.outcome.value == "skipped" and measurement.value is None
        (output / "local-test-inputs.json").write_text("[]")

    monkeypatch.setattr(pilot, "capture", no_network_capture)
    await pilot.main(design_path, tmp_path)
    receipt = json.loads((tmp_path / "witnesses.json").read_text())
    assert receipt["authorized_browser_urls"] == []
    assert receipt["browser"] is None


def test_published_receipt_has_real_matched_change_and_unchanged_control() -> None:
    report = json.loads((LABEL.parent / "results-2026-12-01-mchorse-article.json").read_text())
    receipt = json.loads((LABEL.parent / "receipts-2026-12-01-mchorse-article.json").read_text())
    design = json.loads(LABEL.read_text())
    digest = hashlib.sha256(LABEL.read_bytes()).hexdigest()
    assert digest == receipt["labels_sha256"] == report["labels_sha256"]
    assert receipt["run_id"] == report["results"][0]["snapshot_run_id"]
    assert report["mode"] == "live_capture" and report["counts"] == {"match": 1}
    assert receipt["browser"]["article_paragraphs_changed"] is True
    for mode in ("direct", "browser"):
        assert receipt[mode]["passages"] == {p["id"]: p[mode] for p in design["passages"]}
    assert receipt["direct"]["fingerprint"] != receipt["browser"]["fingerprint"]
    assert receipt["browser"]["requests"] == design["protocol"]["effective_browser_max"] == 2
    assert receipt["browser"]["third_party_requests"] == receipt["interactions"] == 0
