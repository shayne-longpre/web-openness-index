"""Re-run the collector on public reductions and, when available, original HTTP captures."""

import asyncio
import gzip
import hashlib
import json
from pathlib import Path
from typing import Any
from urllib.parse import urljoin

import httpx
import pytest

from web_openness.config import ScanConfig
from web_openness.pipeline import Scanner
from web_openness.probes import HomepageProbe, MetadataProbe, OpenAPIProbe, RobotsProbe
from web_openness.probes.static_access import StaticAccessProbe

ROOT = Path(__file__).resolve().parents[1]
PUBLIC = ROOT / "validation"
INPUTS = json.loads((PUBLIC / "inputs-agent-static.json").read_text())
LABELS = (PUBLIC / "labels-agent-static.json").read_bytes()
EXPECTED = json.loads(LABELS)
REPORT = PUBLIC / "results-2026-12-17-agent-static.json"
EMPTY = {"scheme_required": 0, "anonymous_option": 0, "empty": 0, "unspecified": 0}


def expected(name: str) -> tuple[str, dict[str, Any] | None, str]:
    if name in EXPECTED["operations"]:
        row = EXPECTED["operations"][name]
        if row["inherited_get"] is None:
            return "skipped", None, row["why"]
        return (
            "observed",
            {
                "get_head": {
                    **EMPTY,
                    "scheme_required": row["inherited_get"],
                    "empty": row["cleared_get"],
                },
                "post_put_patch_delete": {**EMPTY, "scheme_required": row["inherited_post"]},
                "other": EMPTY,
                "incomplete": False,
            },
            row["why"],
        )
    row = EXPECTED["declarations"][name]
    if row["scope"] == "unavailable":
        return "error", None, row["why"]
    forms = None if row["scope"] == "headers" else 0
    return (
        "observed" if row["discovery"] else "no_evidence",
        {
            "discovery": row["discovery"],
            "webmcp_forms": forms,
            "webmcp_autosubmit": forms,
            "incomplete": row["scope"] != "complete",
        },
        row["why"],
    )


def originals(source: Path, digest: str) -> dict[str, Any]:
    raw = source.read_bytes()
    assert hashlib.sha256(raw).hexdigest() == digest
    if source.suffix == ".gz":
        rows = json.loads(gzip.decompress(raw))["requests"][:2]
        return {row["url"]: row for row in rows}
    return {row["requested_url"]: row for row in json.loads(raw)}


async def replay(name: str, *, full: bool) -> dict[str, Any]:
    case = INPUTS[name]
    page = case["page"]
    robots = urljoin(page, "/robots.txt")
    urls = [robots, page]
    if "description" in case:
        urls.append(case["description"])
    if full:
        saved = originals(ROOT / "data/validation" / case["source"], case["sha256"])
        assert list(saved) == urls
    calls: list[str] = []

    def respond(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        assert request.method == "GET" and url == urls[len(calls)]
        calls.append(url)
        if full:
            row = saved[url]
            assert not row["error"] and not row["truncated"] and row.get("final_url", url) == url
            headers = {
                k: v
                for k, v in row["headers"].items()
                if k in {"content-type", "link", "cf-mitigated", "x-amzn-waf-action"}
            }
            return httpx.Response(row["status"], headers=headers, content=row["text"].encode())
        if url == robots:
            return httpx.Response(200, text="User-agent: *\nAllow: /")
        if url == page:
            html = "<html>" + case.get("html", "") + "</html>"
            if case.get("oversize"):
                html = html.ljust(500_001)
            return httpx.Response(
                case.get("status", 200), html=html, headers={"Link": case.get("link", "")}
            )
        return httpx.Response(case["description_status"], json=case.get("spec"))

    api = name in EXPECTED["operations"]
    probes = (MetadataProbe(), OpenAPIProbe()) if api else (StaticAccessProbe(),)
    scan = await Scanner(
        ScanConfig(
            page_mode=True,
            request_budget=len(urls),
            request_delay_seconds=0,
            max_response_bytes=1_500_000,
            politeness_db_path=None,
            transient_retry_limit=0,
        ),
        probes=(RobotsProbe(), HomepageProbe(), *probes),
        transport=httpx.MockTransport(respond),
    ).scan(page)
    assert calls == urls and not scan.errors
    signal = "agent.api_operations" if api else "agent.access_declarations"
    obs = scan.observations[signal]
    assert [e.source_url for e in obs.evidence] == urls[1:]
    if full:
        assert [e.content_sha256 for e in obs.evidence] == [saved[u]["sha256"] for u in urls[1:]]
    outcome, value, evidence = expected(name)
    assert obs.outcome == outcome and obs.value == value, (name, obs.outcome, obs.value)
    return {
        "case": name,
        "signal": signal,
        "value_path": [],
        "actual_outcome": obs.outcome.value,
        "actual_value": obs.value,
        "evidence": evidence,
        "result": "match",
    }


@pytest.mark.parametrize("full", [False, True], ids=["public", "original"])
@pytest.mark.parametrize("name", INPUTS)
async def test_agent_replay(name: str, full: bool) -> None:
    if full and not (ROOT / "data/validation" / INPUTS[name]["source"]).exists():
        pytest.skip("original responses are private; run public replay")
    results = json.loads(REPORT.read_text())["results"]
    assert [await replay(name, full=full)] == [row for row in results if row["case"] == name]


def test_agent_panel() -> None:
    report = json.loads(REPORT.read_text())
    assert report["labels_sha256"] == hashlib.sha256(LABELS).hexdigest()
    assert report["case_count"] == len(INPUTS) == len(report["results"])
    assert report["counts"] == {"match": len(INPUTS)}
    assert set(INPUTS) == EXPECTED["declarations"].keys() | EXPECTED["operations"].keys()


async def report() -> None:
    rows = [await replay(name, full=True) for name in INPUTS]
    print(
        json.dumps(
            {
                "mode": "offline_agent_replay",
                "scope": "Saved declarations and inline operation counts, not working access.",
                "labels_sha256": hashlib.sha256(LABELS).hexdigest(),
                "live_requests": 0,
                "case_count": len(INPUTS),
                "signal_count": 2,
                "counts": {"match": len(rows)},
                "results": rows,
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    asyncio.run(report())
