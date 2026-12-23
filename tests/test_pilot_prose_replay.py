"""Matched, private paragraph comparisons in two fresh offline contexts."""

import json
import os
from dataclasses import replace
from importlib import import_module
from pathlib import Path
from types import ModuleType
from typing import Any

import httpx
import pytest

from web_openness.client import SiteClient
from web_openness.config import ScanConfig


@pytest.fixture
def replay(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1]))
    return import_module("scripts.pilot_prose_replay")


def matched() -> dict[str, Any]:
    state = dict(
        region="main", prose="unchanged", visible_text_chars=22, script_errors=0, served_assets=1
    )
    return dict(
        **state,
        paired_prose=state,
        settled=True,
        same_text=True,
        frontmost=False,
        paragraphs_laid_out=True,
        active_missing=True,
    )


@pytest.mark.parametrize(
    "field,value",
    [
        ("region", "article"),
        ("prose", "changed"),
        ("script_errors", 1),
        ("served_assets", 0),
        ("visible_text_chars", 0),
        ("visible_text_chars", True),
    ],
)
def test_different_or_missing_evidence_does_not_count(
    replay: ModuleType, field: str, value: object
) -> None:
    case = matched()
    for target in (case, case["paired_prose"]):
        before = target[field]
        target[field] = value
        assert not replay._matched(case)
        target[field] = before
    assert replay._matched(case)


def test_partial_layout_and_unstable_results_stay_unconfirmed(replay: ModuleType) -> None:
    one = matched()
    checks = [
        None,
        one,
        *[one | {key: False} for key in ("settled", "same_text", "paragraphs_laid_out")],
    ]
    assert replay._counts(checks) == dict(
        eligible=5, paired=4, corroborated=1, unchanged=1, changed=0, frontmost=0, missing_files=1
    )


def test_replay_is_scoped_to_visits_and_never_replaces_an_earlier_confirmation(
    replay: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    target = tmp_path / "prose.json"
    monkeypatch.setattr(replay, "OUT", target)
    identity = dict(host="example.org", at="date", html_sha256="sha", source="recovery")
    fields = {k: dict(status="unknown") for k in (*replay.evidence.KEYS, "agent.webmcp_forms")}
    visit = dict(**identity, page_outcome="html", cells=fields)
    row = dict(sample="example.org", project=visit)
    assert replay.with_prose([row], {}) == ({}, None)
    data = dict(
        cohort=replay.ref.COHORT,
        total=105,
        works={"one.test": dict(check=matched()), "two.test": dict(check=None)},
        landings={"example.org": dict(visit=identity, check=matched())},
    )
    target.write_text(json.dumps(data))
    refs, stats = replay.with_prose([row], {})
    assert stats["landings"]["corroborated"] == stats["works"]["corroborated"] == 1
    assert stats["works"]["eligible"] == 2
    assert replay.evidence.summary([row], refs)["sites"]["complete"] == 0
    assert (
        replay.evidence.summary([row], refs)["by_check"][replay.evidence.PROSE]["corroborated"] == 1
    )
    assert replay.with_prose([row], refs)[1]["landings"]["eligible"] == 0
    assert fields[replay.evidence.PROSE]["status"] == "unknown"
    for k in identity:
        new = dict(row, followup=dict(measurement=visit | {k: "different"}))
        stale, stats = replay.with_prose([new], {})
        assert not stale and not stats["landings"]["eligible"]
        assert stats["works"]["corroborated"] == 1
    target.write_text(json.dumps(data | {"cohort": "other"}))
    with pytest.raises(ValueError, match="cached page"):
        replay.with_prose([row], {})


def test_linked_samples_require_the_exact_work_and_never_substitute_for_landings(
    replay: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    path = tmp_path / "linked.json"
    monkeypatch.setattr(replay, "OUT", path)
    identity = dict(host="site.test", at="then", html_sha256="linked", source="followup")
    work = dict(**identity, page_outcome="html")
    project = dict(host="site.test", html_sha256="home", page_outcome="html", work=work)
    row = dict(sample="site.test", project=project)
    assert not replay.linked_samples([row])
    check = matched()
    check["prose"] = check["paired_prose"]["prose"] = "changed"
    check["control"] = matched()
    entry = dict(visit=identity, check=check)
    data = dict(cohort=replay.ref.COHORT, total=105, works={"site.test": entry}, landings={})
    path.write_text(json.dumps(data))
    assert replay.linked_samples([row, row]) == {"site.test"}
    refs, stats = replay.with_prose([row], {})
    assert refs == {} and stats["works"]["unchanged_without_scripts"] == 1
    assert not stats["landings"]["eligible"]
    assert not replay.linked_samples([dict(row, followup=dict(group="later"))])
    for key in (*identity, "page_outcome"):
        changed = dict(row, project=dict(project, work=work | {key: "different"}))
        assert not replay.linked_samples([changed])
    check["control"]["paragraphs_laid_out"] = False
    path.write_text(json.dumps(data))
    assert not replay.with_prose([row], {})[1]["works"]["unchanged_without_scripts"]


@pytest.mark.skipif(os.getenv("WOI_BROWSER_TESTS") != "1", reason="opt-in Chromium")
async def test_browser_frontmost_is_not_merely_a_nonempty_paragraph(replay: ModuleType) -> None:
    home = "https://example.org/"
    original = "<article><p>Original example</p></article>"
    cases = {
        "/clear": original + "<script src='/not-captured.js'></script>",
        "/overlay": original
        + "<aside style='position:fixed;inset:0;background:white'>Notice</aside>",
        "/hidden": original + "<style>p{display:none}</style><div>Other text</div>",
        "/changed": original
        + "<script>document.querySelector('p').textContent='Updated example'</script>",
        "/throw": original + "<script>throw Error('script failure')</script>",
    }
    transport = httpx.MockTransport(
        lambda req: httpx.Response(
            200, headers={"content-type": "text/html"}, text=cases[req.url.path]
        )
    )
    checks = {}
    async with (
        SiteClient(ScanConfig(request_delay_seconds=0), transport=transport) as client,
        replay.ref.paired.chrome.SavedBrowser() as engine,
    ):
        for path in cases:
            page = await client.get(home.rstrip("/") + path)
            checks[path] = await replay._work_check(engine.browser, engine.browser, page, {})
        with pytest.raises(ValueError, match="invalid archived"):
            await replay.compare(engine.browser, engine.browser, replace(page, body=b"other"), {})
        work = dict(
            host="example.org",
            at=page.evidence.started_at.isoformat(),
            html_sha256=page.evidence.content_sha256,
            source="followup",
            page_outcome="html",
        )
        sample = {"example.org": dict(project=dict(host="example.org", work=work))}
        assert replay._work_id(page, sample)["at"] == work["at"]
        with pytest.raises(ValueError, match="unknown linked"):
            replay._work_id(page, {})
        for key in replay.IDENTITY:
            original_value = work[key]
            work[key] = "different"
            with pytest.raises(ValueError, match="different linked"):
                replay._work_id(page, sample)
            work[key] = original_value
    assert replay._matched(checks["/clear"])
    assert checks["/clear"]["frontmost"] and checks["/clear"]["active_missing"]
    assert replay._matched(checks["/overlay"]) and not checks["/overlay"]["frontmost"]
    assert not replay._matched(checks["/hidden"])
    assert replay._matched(checks["/changed"]) and checks["/changed"]["prose"] == "changed"
    control = checks["/changed"]["control"]
    assert replay._matched(control) and control["prose"] == "unchanged"
    assert not replay._matched(checks["/throw"])
    assert all(
        x not in json.dumps(checks) for x in ("Original", "Updated", "Notice", "example.org")
    )
