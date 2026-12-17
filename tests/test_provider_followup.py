"""Replay sanitized website responses; never contact a publisher or send a cookie."""

import asyncio
import hashlib
import json
from pathlib import Path
from typing import Any

import httpx
import pytest

from web_openness.client import MAX_COOKIE_NAMES
from web_openness.config import ScanConfig
from web_openness.pipeline import Scanner
from web_openness.probes import HomepageProbe, ResponseProbe, RobotsProbe
from web_openness.probes.dns_metadata import DNSMetadataProbe, _DNSLookup

ROOT = Path(__file__).resolve().parents[1]
LABELS = ROOT / "validation/labels-2026-12-16-provider-followup.json"
RESULTS = ROOT / "validation/results-2026-12-16-provider-followup.json"
CASES = json.loads(LABELS.read_text())["cases"]
COOKIES = json.loads((ROOT / "validation/cookie-transfer.json").read_text())["cases"]


async def replay(
    case: dict[str, Any], headers: dict[str, str], cookies: list[str]
) -> list[dict[str, Any]]:
    """Exercise the actual HTTP client, robots capture and response classifier."""
    host = case["host"]
    url = f"https://{host}/robots.txt"

    def respond(request: httpx.Request) -> httpx.Response:
        assert str(request.url) == url
        return httpx.Response(
            case["status"],
            headers=[*headers.items(), *(("set-cookie", f"{name}=unused") for name in cookies)],
        )

    snapshot = await Scanner(
        ScanConfig(request_budget=1, request_delay_seconds=0, politeness_db_path=None),
        probes=(RobotsProbe(), ResponseProbe()),
        transport=httpx.MockTransport(respond),
    ).scan(host)
    assert snapshot.request_count == 1 and not snapshot.errors
    rows = []
    for name in ("cdn", "bot_management_hints"):
        key = "infrastructure." + name
        item = snapshot.observations[key]
        assert [(e.source_url, e.http_status) for e in item.evidence] == [(url, case["status"])]
        expected = case[name]
        match = item.value == expected and item.outcome == (
            "observed" if expected else "no_evidence"
        )
        rows.append(
            {
                "case": host,
                "signal": key,
                "value_path": [],
                "evidence": case["evidence"],
                "expected_value": expected,
                "actual_value": item.value,
                "actual_outcome": item.outcome,
                "result": "match" if match else "mismatch",
            }
        )
    return rows


@pytest.mark.parametrize("case", CASES, ids=[c["host"] for c in CASES])
async def test_saved_provider_markers(case: dict[str, Any]) -> None:
    receipt = json.loads(RESULTS.read_text())
    assert hashlib.sha256(LABELS.read_bytes()).hexdigest() == receipt["labels_sha256"]
    actual = await replay(case, case["headers"], case["cookies"])
    assert actual == [r for r in receipt["results"] if r["case"] == case["host"]]
    assert all(r["result"] == "match" for r in actual)

    # Original private headers and names must give the very same answer.
    path = ROOT / "data/validation" / (case["source"] + "-inputs.json")
    if path.exists():
        raw = json.loads(path.read_text())[0]
        assert raw["requested_url"] == raw["final_url"] == f"https://{case['host']}/robots.txt"
        assert raw["status"] == case["status"] and not raw["error"]
        assert case["headers"].keys() <= raw["headers"].keys()
        assert set(case["cookies"]) <= set(raw["cookie_names"])
        assert actual == await replay(case, raw["headers"], raw["cookie_names"])


@pytest.mark.parametrize("case", COOKIES, ids=lambda row: row["id"])
async def test_cookie_names_in_response_traces(case: dict[str, Any]) -> None:
    # Published excerpts exercise the page path. The three local controls were
    # rules responses; do not invent a homepage visit for any of them.
    is_rules = "capture" in case
    if is_rules:
        path = ROOT / "data/validation" / case["capture"] / f"{case['id']}-inputs.json"
        if path.exists():
            (raw,) = json.loads(path.read_text())
            assert (raw["requested_url"], raw["sha256"]) == (case["source"], case["sha256"])
            assert (raw["status"], raw["cookie_names"]) == (case["status"], case["names"])

    def respond(request: httpx.Request) -> httpx.Response:
        assert "cookie" not in request.headers
        if not is_rules and request.url.path == "/robots.txt":
            return httpx.Response(404)
        assert request.url.path == ("/robots.txt" if is_rules else "/")
        headers = [("Set-Cookie", f"{name}=test-only; Secure") for name in case["names"]]
        return httpx.Response(case["status"], headers=headers)

    probes = (RobotsProbe(),) if is_rules else (RobotsProbe(), HomepageProbe())
    result = await Scanner(
        ScanConfig(request_delay_seconds=0, politeness_db_path=None, max_redirects=0),
        probes=(*probes, ResponseProbe()),
        transport=httpx.MockTransport(respond),
    ).scan(case["domain"])
    assert not result.errors and result.request_count == (1 if is_rules else 2)
    finding = result.observations["infrastructure.bot_management_hints"]
    assert finding.value == case["expected"]
    assert finding.outcome == ("observed" if case["expected"] else "no_evidence")
    assert [e.http_status for e in finding.evidence] == [case["status"]]
    assert "test-only" not in result.model_dump_json()
    assert result.observations["infrastructure.challenge_response"].value is None


@pytest.mark.parametrize("first", [True, False])
async def test_cookie_cap_never_turns_an_omitted_name_into_an_absence(first: bool) -> None:
    def respond(request: httpx.Request) -> httpx.Response:
        names = [f"session{i}" for i in range(MAX_COOKIE_NAMES)]
        names.insert(0 if first else len(names), "_abck")
        return httpx.Response(200, headers=[("Set-Cookie", f"{n}=x") for n in names])

    result = await Scanner(
        ScanConfig(politeness_db_path=None),
        probes=(RobotsProbe(), ResponseProbe()),
        transport=httpx.MockTransport(respond),
    ).scan("example.org")
    item = result.observations["infrastructure.bot_management_hints"]
    assert item.value == (["akamai"] if first else None)
    assert item.outcome == ("observed" if first else "error")
    assert "limit" in item.method
    assert result.observations["infrastructure.cdn"].outcome == "no_evidence"


async def comparison() -> dict[str, Any]:
    rows = [row for case in CASES for row in await replay(case, case["headers"], case["cookies"])]
    matched = sum(row["result"] == "match" for row in rows)
    return {
        "mode": "offline_response_replay",
        "source": LABELS.name,
        "scope": (
            "Selected robots response markers only. No deployment or enforcement determination."
        ),
        "labels_sha256": hashlib.sha256(LABELS.read_bytes()).hexdigest(),
        "live_requests": 0,
        "case_count": len(CASES),
        "counts": {"match": matched, "mismatch": len(rows) - matched},
        "results": rows,
    }


@pytest.mark.parametrize("source", ["A", "NS"])
async def test_gateway_keeps_alias_if_direct_lookup_failed(
    monkeypatch: pytest.MonkeyPatch, source: str
) -> None:
    async def query(_resolver: object, name: str, kind: str, _timeout: float) -> _DNSLookup:
        if name == "tollbit.example.org":
            if kind == "CNAME":
                return _DNSLookup(error="timed out")
            if kind == source:
                return _DNSLookup(canonical_name="publisher.tollbit.com")
        return _DNSLookup()

    monkeypatch.setattr("web_openness.probes.dns_metadata._query", query)
    snapshot = await Scanner(
        ScanConfig(politeness_db_path=None),
        probes=(DNSMetadataProbe(),),
        transport=httpx.MockTransport(lambda _: pytest.fail("unexpected HTTP request")),
    ).scan("news.example.org")
    value = snapshot.observations["agent.tollbit_gateway"].value
    assert value["basis"] == "provider_named_dns"
    assert value["record_types"] == ["CNAME"]
    assert value["complete"] is False
    assert snapshot.request_count == 0


if __name__ == "__main__":
    print(json.dumps(asyncio.run(comparison()), indent=2))
