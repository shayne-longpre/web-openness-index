"""Public reductions from the 17 December sample, plus private offline replays."""

import hashlib
import json
import sys
from importlib import import_module
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
pilot = import_module("scripts.replay_static_pilot")


def saved(path: str, body: str, status: int = 200) -> dict[str, Any]:
    return {
        "url": "https://press.test" + path,
        "at": "2026-12-17T23:00:00+00:00",
        "text": body,
        "sha256": hashlib.sha256(body.encode()).hexdigest(),
        "error": None,
        "status": status,
        "truncated": False,
        "cookie_names": [],
        "robots_tags": [],
        "headers": {"content-type": "text/plain" if path == "/robots.txt" else "text/html"},
    }


@pytest.mark.asyncio
async def test_phys_path_change_and_baltimore_reservation() -> None:
    # Reduced rules from phys.org; TDM meta from the Baltimore Sun, tested together.
    rules = "User-Agent: ClaudeBot\nDisallow: /news/\nUser-Agent: GPTBot\nDisallow: /news/"
    tdm = '<meta name="tdm-reservation" content="1">'
    rows = [
        saved("/robots.txt", rules),
        saved("/", tdm + '<a rel="bookmark" href="/news/example">News</a>'),
        saved("/news/example", tdm + "<article><p>Private text</p></article>"),
    ]
    result = await pilot.analyze({"host": "press.test", "requests": rows, "end": "work"})
    assert result["root_excludes"] == []
    assert set(result["work_excludes"]) == {"gptbot", "claudebot"}
    assert not result["wildcard"] and result["named"] == ["claudebot", "gptbot"]
    for page in ("home", "work"):
        assert result[page]["terms"] == {"tdm_reservation": {"meta": ["1"]}}
    assert "Private text" not in json.dumps(result)
    rows[-1]["text"] = "changed"
    with pytest.raises(ValueError, match="verified"):
        await pilot.analyze({"host": "press.test", "requests": rows, "end": "work"})


@pytest.mark.asyncio
async def test_no_rules_no_invention_and_defaults_are_not_named() -> None:
    for status in (301, 403, 429):
        denied = saved("/robots.txt", "User-agent: *\nDisallow: /", status)
        row = await pilot.analyze(
            {"host": "press.test", "end": "rules_unknown", "requests": [denied]}
        )
        assert "root_excludes" not in row and "home" not in row
    rules = saved("/robots.txt", "User-agent: *\nDisallow: /\nUser-agent: GPTBot\nAllow: /")
    result = await pilot.analyze({"host": "press.test", "end": "excluded", "requests": [rules]})
    assert result["named"] == ["gptbot"] and result["wildcard"]
    assert len(result["root_excludes"]) == 9 and "gptbot" not in result["root_excludes"]
    assert "other_named" not in result


@pytest.mark.asyncio
async def test_no_false_absence_from_partial_pages() -> None:
    for key, value, want in [("status", 302, "redirect"), ("truncated", True, "truncated")]:
        page = saved("/", "<form toolname=lookup tooldescription=read></form>")
        page[key] = value
        data = {
            "host": "press.test",
            "end": "home",
            "requests": [saved("/robots.txt", "User-agent: *"), page],
        }
        report = await pilot.analyze(data)
        assert report["home"] == {"result": want}


@pytest.mark.asyncio
async def test_200_plain_text_challenge_is_not_permission() -> None:
    # Ask a Manager sent ordinary-looking rules AND an explicit challenge header.
    rules = saved("/robots.txt", "User-agent: *\nAllow: /")
    rules["headers"]["cf-mitigated"] = "challenge"
    capture = {"host": "press.test", "end": "rules_unknown", "requests": [rules]}
    row = await pilot.analyze(capture)
    assert row["rules"] == "challenge_or_ambiguous" and "root_excludes" not in row
    rules["text"] = ""
    with pytest.raises(ValueError, match="verified"):
        await pilot.analyze(capture)


def test_published_results_keep_all_sites_and_only_reduced_evidence() -> None:
    rows = [json.loads(line) for line in pilot.REPORT.read_text().splitlines()]
    assert [r["host"] for r in rows] == pilot.frame()
    assert "://" not in pilot.REPORT.read_text()
    by_host = {r["host"]: r for r in rows}
    rules = [set(r["root_excludes"]) for r in rows if "root_excludes" in r]
    assert len(rules) == 207
    text = (ROOT / "docs/static-pilot.md").read_text()
    for names in pilot.PANEL.values():
        some = sum(bool(set(names) & blocked) for blocked in rules)
        all_names = sum(set(names) <= blocked for blocked in rules)
        assert f"| {some} / 207 ({some / 207:.0%}) | {all_names} / 207 |" in text
    assert sum(row.get("home", {}).get("result") == "html" for row in rows) == 127
    assert sum(row.get("work", {}).get("result") == "html" for row in rows) == 47
    payment = by_host["www.telegraph.co.uk"]["home"]
    assert payment["terms"] == {"payment_page_links": "tollbit"}
    assert {"mcp_descriptor", "agent_manifest", "ai_catalog"} <= set(payment["header_discovery"])
    for r in rows:
        assert len(r["status"]) <= 3
        if "dispatches" in r:
            assert sum(s is not None for s in r["status"]) <= r["dispatches"] <= 3
        if "root_excludes" in r:
            assert r["rules"] in {"missing", "parsed"}
        if r.get("work"):
            assert r["home"]["result"] == "html"
            assert len(r["work_url_sha256"]) == 64
        for key in ("home", "work"):
            p = r.get(key, {})
            if p.get("result") != "html":
                assert not {"article", "pay_hint", "login", "agent"} & p.keys()
    for host, prose in (
        ("www.baltimoresun.com", "none"),
        ("hbr.org", "short"),
        ("www.thenation.com", "substantial"),
    ):
        work = by_host[host]["work"]["article"]
        assert work["prose"] == prose and work["free_declaration"] == "no"
    assert by_host["www.askamanager.org"]["rules"] == "challenge_or_ambiguous"
    assert by_host["docs.langchain.com"]["home"]["agent_card"] == 1
    assert by_host["www.thenation.com"]["work"]["snippet_exclusions"] == ["div", "section"]
    phys = by_host["phys.org"]
    assert set(phys["work_excludes"]) - set(phys["root_excludes"]) == {"gptbot", "claudebot"}


@pytest.mark.asyncio
async def test_replay_full_sample_when_available() -> None:
    if not all((pilot.OUT / (h + ".json.gz")).exists() for h in pilot.frame()):
        pytest.skip("needs the full set of private local captures")
    public = [json.loads(line) for line in pilot.REPORT.read_text().splitlines()]
    assert [row async for row in pilot.replay()] == public
