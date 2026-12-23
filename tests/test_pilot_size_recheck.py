"""An approved byte-limit recheck is not permission to follow a new route."""

import gzip
import hashlib
import json
from dataclasses import replace
from datetime import UTC, datetime
from functools import partial
from importlib import import_module
from pathlib import Path
from types import ModuleType
from typing import Any

import httpx
import pytest

HOST = "example.org"
ROOT = "https://example.org/"
RULES = ROOT + "robots.txt"
LANDING = ROOT + "de-de"
OLD = "2025-01-01T00:00:00Z"


def digest(visit: dict[str, Any]) -> str:
    return hashlib.sha256(json.dumps(visit, sort_keys=True).encode()).hexdigest()


@pytest.fixture
def trial(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1]))
    trial = import_module("scripts.pilot_size_recheck")
    pairs = trial.pairs
    target = dict(host=HOST, domain=HOST, url=ROOT, review_status="eligible")
    measurement = dict(
        host=HOST,
        sample=HOST,
        source="crux-wave-1",
        at=OLD,
        rules_outcome="parsed",
        page_outcome="truncated",
        rules_status=200,
        page_status=200,
    )
    visit = dict(
        host=HOST,
        source="crux-wave-1",
        redirects=[dict(url=ROOT, status=302, safe_redirect=LANDING)],
        requests=[
            dict(url=RULES, status=200, truncated=False),
            dict(url=LANDING, status=200, truncated=True, at=OLD),
        ],
    )
    panel = dict(sample=HOST, project=measurement)
    (tmp_path / "panel.jsonl").write_text(json.dumps(panel) + "\n")
    monkeypatch.setattr(trial, "PINS", {digest(visit)})
    monkeypatch.setattr(trial, "OUT", tmp_path / "size-recheck")
    monkeypatch.setattr(pairs.sources, "OUT", tmp_path)
    monkeypatch.setattr(pairs.sources, "primary", lambda t: visit if t == target else None)
    monkeypatch.setattr(pairs, "plan", lambda: ({HOST: target}, {}))
    monkeypatch.setattr(pairs, "expansion", lambda q: q)
    monkeypatch.setattr(pairs, "load", lambda q: {})
    monkeypatch.setattr(pairs, "next_checkpoint", lambda q, rows: 0)
    monkeypatch.setattr(pairs, "OUT", tmp_path)
    monkeypatch.setattr(pairs.follow, "_paused", lambda: False)
    monkeypatch.setattr(pairs.runner, "paused", lambda: False)
    monkeypatch.setattr(pairs.runner.first_wave, "OUT", tmp_path)
    cease = tmp_path / "cease"
    cease.touch()
    monkeypatch.setattr(pairs.runner.pilot, "CEASE", cease)
    return trial


@pytest.mark.parametrize(
    "change",
    [
        "digest",
        "policy",
        "page",
        "path",
        "cooldown",
        "source",
        "host",
        "opt_out",
        "timezone",
        "rules_status",
        "page_status",
        "error",
    ],
)
def test_pin_does_not_override_eligibility_or_cooldown(
    trial: ModuleType, change: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    targets, queue = trial.pairs.plan()
    target = targets[HOST]
    original = trial.reviewed(targets, queue)[HOST]["primary"]["measurement"]
    visit = trial.pairs.sources.primary(target)
    policy, page = visit["requests"]
    if change == "digest":
        visit["note"] = "not part of the review"
    elif change == "policy":
        policy["truncated"] = True
    elif change == "page":
        page["truncated"] = False
    elif change == "path":
        page["url"] = ROOT + "en"
    elif change == "cooldown":
        original["at"] = page["at"] = datetime.now(UTC).isoformat()
    elif change == "source":
        original["source"] = "paired"
    elif change == "host":
        original["sample"] = "other.org"
    elif change == "opt_out":
        target["review_status"] = "opt_out"
    elif change == "timezone":
        original["at"] = page["at"] = OLD.removesuffix("Z")
    elif change in {"rules_status", "page_status"}:
        original[change] = 403
    elif change == "error":
        page["error"] = "timeout"
    if change != "digest":
        monkeypatch.setattr(trial, "PINS", {digest(visit)})
    with pytest.raises(ValueError, match="body-limit"):
        trial.job(target, original, visit)


def test_recheck_never_enlarges_the_cohort(
    trial: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    targets, _ = trial.pairs.plan()
    with pytest.raises(ValueError, match="overlapping"):
        trial.reviewed(targets, {HOST: "paired"})
    monkeypatch.setattr(trial, "PINS", trial.PINS | {"missing"})
    with pytest.raises(ValueError, match="cohort"):
        trial.reviewed(targets, {})


def mock_web(trial: ModuleType, monkeypatch: pytest.MonkeyPatch, case: str) -> list[str]:
    requests: list[str] = []
    # Scale down both limits so the end of the form is beyond the original cap.
    original = trial.pairs.panel.CONFIG
    assert trial.CONFIG.max_response_bytes == 2 * original.max_response_bytes
    assert trial.CONFIG.request_budget == 2
    monkeypatch.setattr(trial.pairs.panel, "CONFIG", replace(original, max_response_bytes=256))
    config = replace(
        trial.CONFIG, request_delay_seconds=0, politeness_db_path=None, max_response_bytes=512
    )
    monkeypatch.setattr(trial, "CONFIG", config)

    class Transport(httpx.MockTransport):
        def __init__(self, pace: Any) -> None:
            super().__init__(self.reply)
            self.dispatch: list[str] = []

        def reply(self, request: httpx.Request) -> httpx.Response:
            self.dispatch.append(datetime.now(UTC).isoformat())
            requests.append(str(request.url))
            assert request.method == "GET" and len(requests) <= 2
            if str(request.url) == RULES:
                if case == "policy_redirect":
                    return httpx.Response(302, headers={"location": "/robots.default.txt"})
                rule = "Disallow: /de-de" if case == "denied" else "Allow: /"
                return httpx.Response(200, text="User-agent: *\n" + rule)
            assert str(request.url) == LANDING
            if case == "page_redirect":
                return httpx.Response(302, headers={"location": "/fr"})
            body = "<p>private copy</p>" + " " * (600 if case == "over" else 270)
            return httpx.Response(200, html=body + "<form toolname=ask tooldescription=Ask></form>")

    runner = trial.canary.runner
    monkeypatch.setattr(runner, "recover", partial(runner.recover, transport_factory=Transport))
    return requests


@pytest.mark.parametrize(
    ("case", "outcome", "page_sent"),
    [
        ("ok", "html", True),
        ("over", "truncated", True),
        ("denied", "excluded", False),
        ("policy_redirect", "not_attempted", False),
        ("page_redirect", "redirect", True),
    ],
)
async def test_one_exact_path_fresh_rules_no_redirects_and_no_reopening(
    trial: ModuleType, monkeypatch: pytest.MonkeyPatch, case: str, outcome: str, page_sent: bool
) -> None:
    requests = mock_web(trial, monkeypatch, case)
    await trial.run(0)
    assert not requests and not trial.OUT.exists()
    await trial.run(1)
    await trial.run(1)
    assert requests == [RULES] + ([LANDING] if page_sent else [])
    targets, queue = trial.pairs.plan()
    extra: dict[str, Any] = {}
    trial.apply(extra, targets, queue)
    measurement = extra[HOST]["measurement"]
    assert measurement["source"] == "size_recheck" and measurement["page_outcome"] == outcome
    assert "private copy" not in json.dumps(extra)
    if case == "ok":
        assert measurement["cells"]["agent.webmcp_forms"] == dict(status="observed", value=1)
        benchmark = import_module("scripts.pilot_browser_benchmark")
        page = await benchmark.captured(targets[HOST], measurement)
        assert "private copy" in page.text
    else:
        assert measurement["cells"]["agent.webmcp_forms"]["status"] not in {
            "observed",
            "no_evidence",
        }
    with pytest.raises(ValueError, match="overlapping"):
        trial.apply(extra, targets, queue)


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("stage", "paired"),
        ("entry", ROOT),
        ("previous_digest", "stale"),
        ("measurement.source", "paired"),
        ("measurement.at", OLD),
        ("measurement.page_status", 403),
        ("measurement.host", "other.org"),
        ("measurement.html_sha256", "stale"),
        ("capture.host", "other.org"),
        ("capture.end", "excluded"),
        ("capture.rules_redirects", [{"status": 302}]),
        ("capture.requests.0.url", ROOT + "other-policy.txt"),
        ("capture.requests.0.at", OLD),
        ("capture.requests.0.text", ""),
        ("capture.requests.1.url", ROOT),
        ("capture.requests.1.final_url", ROOT + "fr"),
        ("capture.requests.1.status", 403),
        ("capture.requests.1.truncated", True),
        ("capture.requests.1.text", "unexpected HTML"),
        ("capture.requests.1.text", ""),
        ("capture", None),
        ("status", [200, 302, 200]),
    ],
)
async def test_replay_refuses_an_unrelated_measurement(
    trial: ModuleType, monkeypatch: pytest.MonkeyPatch, field: str, value: object
) -> None:
    mock_web(trial, monkeypatch, "ok")
    await trial.run(1)
    path = trial.OUT / (HOST + ".json.gz")
    row = trial.pairs.sources._read(path)
    record = row["result"]
    *parents, key = field.split(".")
    for part in parents:
        record = record[int(part) if part.isdigit() else part]
    record[key] = value
    path.write_bytes(gzip.compress(json.dumps(row).encode()))
    with pytest.raises(ValueError):
        trial.apply({}, *trial.pairs.plan())


def test_plain_notices_are_clear_stops_not_http_errors_or_usable_pages(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1]))
    quality = import_module("scripts.pilot_quality")
    cases = [
        ("html_unavailable", "not_attempted", "notice"),
        ("parsed", "html_retired", "notice"),
        ("missing", "html_not_found", "notice"),
        ("empty", "html_challenge", "access"),
        ("html_captcha", "not_attempted", "access"),
        ("parsed", "missing", "http"),
        ("parsed", "server_error", "http"),
        ("html_instead", "html_not_found", "unclear"),
        ("parsed", "possible_interstitial", "unclear"),
        ("redirect", "html", "redirect"),
        ("parsed", "html", "html"),
    ]
    rows = []
    for rules, page, outcome in cases:
        visit = dict(
            rules_outcome=rules,
            page_outcome=page,
            cells={k: {"status": "unknown"} for k in quality.KEYS},
        )
        assert quality.result(visit) == outcome
        rows.append(dict(project=visit))
    summary = quality.totals(rows)
    assert summary["outcomes"] == dict(notice=3, access=2, http=2, unclear=2, redirect=1, html=1)
    counts = summary["counts"]
    assert counts["clean"] == counts["clear_stop"] == 7
    assert counts["conclusive"] == 8 and counts["complete_render"] == counts["measured"] == 0
