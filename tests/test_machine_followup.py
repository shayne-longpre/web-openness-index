"""Offline checks of the exact destinations, not whether the services work."""

import asyncio
import hashlib
import json
from pathlib import Path
from typing import Any
from urllib.parse import urljoin

import httpx
import pytest

from web_openness.config import ScanConfig
from web_openness.pipeline import Scanner
from web_openness.probes import HomepageProbe, MetadataProbe, RobotsProbe
from web_openness.validation import collector_fingerprint

ROOT = Path(__file__).resolve().parents[1]
RECORDS = ROOT / "validation"
INPUT = json.loads((RECORDS / "inputs-machine-followup.json").read_text())
LABELS = (RECORDS / "labels-machine-followup.json").read_bytes()
CASES = {c["case"]: c for c in json.loads(LABELS)["cases"]}
REPORT = RECORDS / "results-2026-12-16-machine-followup.json"


def source(name: str) -> Path:
    return ROOT / "data/validation" / str(INPUT[name]["dir"]) / f"{name}-inputs.json"


async def compare(name: str, *, full: bool) -> list[dict[str, Any]]:
    case, public = CASES[name], INPUT[name]
    page = case["page"]
    robots = urljoin(page, "/robots.txt")
    if full:
        rows = {r["requested_url"]: r for r in json.loads(source(name).read_text())}
        for url in [robots, page]:
            row = rows[url]
            assert not row["error"] and not row["truncated"] and row["final_url"] == url
            assert hashlib.sha256(row["text"].encode()).hexdigest() == row["sha256"]
        assert rows[page]["sha256"] == public["sha256"]
        assert rows[page]["headers"].get("link") == public.get("link")
    calls = []

    def respond(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        calls.append(url)
        if full:
            row = rows[url]
            headers = {k: v for k, v in row["headers"].items() if k in {"content-type", "link"}}
            return httpx.Response(row["status"], headers=headers, content=row["text"].encode())
        if url == robots:
            return httpx.Response(200, text="User-agent: *\nAllow: /")
        return httpx.Response(200, html=public["html"], headers={"Link": public.get("link", "")})

    scan = await Scanner(
        ScanConfig(page_mode=True, request_budget=2, request_delay_seconds=0),
        probes=(RobotsProbe(), HomepageProbe(), MetadataProbe()),
        transport=httpx.MockTransport(respond),
    ).scan(page)
    assert calls == [robots, page] and not scan.errors
    results = []
    sites = {i["url"]: i["same_site"] for i in scan.observations["agent.interface_links"].value}
    assert sorted(url for url, same in sites.items() if not same) == case.get("extra_mcp", [])
    mcp = case["mcp"] + case.get("extra_mcp", [])
    expected = {
        "mcp": mcp,
        "agent_card": case["agent_card"],
        "interface_links": mcp + case["agent_card"] + case.get("services", []),
    }
    for key, paths in expected.items():
        signal = "agent." + key
        item = scan.observations[signal]
        assert item.outcome == ("observed" if paths else "no_evidence")
        urls = sorted({x["url"] for x in item.value}) if key == "interface_links" else item.value
        assert urls == sorted(urljoin(page, path) for path in paths), (name, signal, urls)
        external = [url for url in urls if sites[url] is False]
        row = {
            "case": "machine-" + name,
            "signal": signal,
            "actual_outcome": item.outcome.value,
            "actual_value": urls,
            "value_path": [],
            "same_site_count": sum(sites[url] is True for url in urls),
            "external_examples": external,
            "evidence": case["why"],
            "result": "match",
        }
        if key == "mcp" and "extra_mcp" in case:
            row["original_expected"] = sorted(urljoin(page, p) for p in case["mcp"])
            assert row["original_expected"] != urls
            row["original_result"] = "mismatch"
        results.append(row)
    return results


@pytest.mark.parametrize("name", CASES)
async def test_machine_destinations(name: str) -> None:
    expected = await compare(name, full=False)
    if source(name).exists():
        assert await compare(name, full=True) == expected
    report = json.loads(REPORT.read_text())
    assert report["labels_sha256"] == hashlib.sha256(LABELS).hexdigest()
    assert expected == [r for r in report["results"] if r["case"] == "machine-" + name]


def test_original_visits_preserve_the_failed_label_and_two_collector_misses() -> None:
    visits = json.loads((RECORDS / "live-machine-followup.json").read_text())
    rows = json.loads(REPORT.read_text())["results"]
    differences = set()
    for row in rows:
        name = row["case"].removeprefix("machine-")
        if name not in visits:
            continue
        assert visits[name]["target"] == CASES[name]["page"]
        key = row["signal"].removeprefix("agent.")
        if visits[name][key] != row.get("original_expected", row["actual_value"]):
            differences.add((name, key))
    assert len(visits) == 7
    assert differences == {
        ("socionet-agent", "mcp"),
        ("climate-rules", "interface_links"),
        ("kasada-html", "interface_links"),
    }


async def report() -> None:
    results = [row for name in CASES for row in await compare(name, full=True)]
    print(
        json.dumps(
            {
                "mode": "offline_discovery_replay",
                "scope": (
                    "Unique link destinations on complete saved pages. Original Socionet MCP "
                    "label missed the external example; raw HTML confirmed it. "
                    "Never a service test."
                ),
                "labels_sha256": hashlib.sha256(LABELS).hexdigest(),
                "capture_code_sha256": collector_fingerprint(),
                "live_requests": 0,
                "case_count": len(CASES),
                "counts": {"match": len(results)},
                "results": results,
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    asyncio.run(report())
