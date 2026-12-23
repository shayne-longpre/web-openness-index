"""A recheck starts from a verified original host, never an inferred redirect target."""

import fcntl
import gzip
import hashlib
import json
from dataclasses import replace
from datetime import UTC, datetime
from functools import partial
from importlib import import_module
from pathlib import Path
from typing import Any

import httpx
import pytest

HOST = "example.org"
ROOT = "https://example.org/"
OLD = "2025-01-01T00:00:00Z"


@pytest.fixture
def trial(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Any:
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1]))
    t = import_module("scripts.pilot_redirect_recheck")
    target = dict(host=HOST, domain=HOST, url=ROOT, review_status="screened_out")
    queue = {HOST: "screened_out"}
    prior = dict(
        host=HOST,
        stage="paired",
        entry=ROOT,
        group=queue[HOST],
        end="home",
        dispatch=[OLD, OLD],
        status=[200, 302],
        stops=["unapproved_path_or_form"],
        measurement=dict(
            host=HOST,
            sample=HOST,
            source="paired",
            at=OLD,
            rules_outcome="parsed",
            page_outcome="redirect",
            rules_status=200,
            page_status=302,
        ),
    )
    source = tmp_path / (HOST + ".json.gz")
    source.write_bytes(gzip.compress(json.dumps({"result": prior}).encode()))
    digest = hashlib.sha256(source.read_bytes()).hexdigest()
    monkeypatch.setattr(t, "PIN", hashlib.sha256(digest.encode()).hexdigest())
    monkeypatch.setattr(t, "SLOTS", (1,))
    monkeypatch.setattr(t, "OUT", tmp_path / "review")
    monkeypatch.setattr(t.pairs, "OUT", tmp_path)
    monkeypatch.setattr(t.canary.runner.first_wave, "OUT", tmp_path)
    monkeypatch.setattr(t.pairs, "plan", lambda: ({HOST: target}, queue))
    monkeypatch.setattr(t.pairs, "expansion", lambda q: q)
    monkeypatch.setattr(t.pairs, "load", lambda q: {HOST: prior})
    monkeypatch.setattr(t.pairs, "next_checkpoint", lambda q, p: 1)
    monkeypatch.setattr(t.pairs.follow, "_paused", lambda: False)
    monkeypatch.setattr(t.canary.runner, "paused", lambda: False)
    cease = tmp_path / "cease"
    cease.touch()
    monkeypatch.setattr(t.canary.runner.pilot, "CEASE", cease)
    monkeypatch.setattr(
        t.canary,
        "CONFIG",
        replace(t.canary.CONFIG, politeness_db_path=None, request_delay_seconds=0),
    )
    return t


async def test_recheck_respects_live_job_claims_and_stop_files(
    trial: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(trial.canary, "collect", lambda *args: pytest.fail("unexpected check"))
    await trial.run(0)
    assert not trial.OUT.exists()
    with pytest.raises(ValueError, match="budget"):
        await trial.run(2)
    with (trial.pairs.OUT / ".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        with pytest.raises(BlockingIOError):
            await trial.run(1)
    (trial.pairs.OUT / "STOP").touch()
    with pytest.raises(SystemExit, match="paused"):
        await trial.run(1)
    (trial.pairs.OUT / "STOP").unlink()
    trial.canary.runner.pilot.CEASE.write_text(HOST)
    with pytest.raises(SystemExit, match="paused"):
        await trial.run(1)
    trial.canary.runner.pilot.CEASE.write_text("")
    (trial.OUT / (HOST + ".json.gz")).touch()
    with pytest.raises(SystemExit, match="Inspect"):
        await trial.run(1)
    monkeypatch.setattr(trial.pairs, "load", lambda q: {})
    with pytest.raises(SystemExit, match="Complete"):
        await trial.run(1)


@pytest.mark.parametrize(
    ("update", "reason"),
    [
        ({"stops": ["different_site"]}, "first-visit"),
        ({"status": [200, 429]}, "first-visit"),
        ({"entry": ROOT + "changed"}, "first-visit"),
        ({"dispatch": [datetime.now(UTC).isoformat()]}, "cooldown"),
        ({"note": "changed"}, "receipts changed"),
    ],
)
async def test_original_evidence_is_pinned(trial: Any, update: dict[str, Any], reason: str) -> None:
    source = trial.pairs.OUT / (HOST + ".json.gz")
    old = trial.pairs.sources._read(source)
    old["result"].update(update)
    source.write_bytes(gzip.compress(json.dumps(old).encode()))
    with pytest.raises(ValueError, match=reason):
        await trial.run(0)


@pytest.mark.parametrize("denied", [True, False])
async def test_replay_exact_hops_and_keep_both_visits(
    trial: Any, monkeypatch: pytest.MonkeyPatch, denied: bool
) -> None:
    requests = []
    landing = ROOT + "fr/accueil"

    class Transport(httpx.MockTransport):
        def __init__(self, pace: object) -> None:
            super().__init__(self.reply)
            self.dispatch: list[str] = []
            self.next_host = 0.0

        def reply(self, request: httpx.Request) -> httpx.Response:
            self.dispatch.append(datetime.now(UTC).isoformat())
            requests.append(str(request.url))
            if request.url.path == "/robots.txt":
                return httpx.Response(302, headers={"location": "/metadata/robots.default.txt"})
            if request.url.path == "/metadata/robots.default.txt":
                rule = "Disallow: /fr" if denied else "Allow: /"
                return httpx.Response(200, text="User-agent: *\n" + rule)
            if request.url.path == "/":
                return httpx.Response(302, headers={"location": "/fr/accueil"})
            return httpx.Response(200, html="<title>Accueil</title><p>private page text</p>")

    recover = partial(trial.canary.runner.recover, transport_factory=Transport)
    monkeypatch.setattr(trial.canary.runner, "recover", recover)
    await trial.run(1)
    await trial.run(1)
    assert requests == [ROOT + "robots.txt", ROOT + "metadata/robots.default.txt", ROOT] + (
        [] if denied else [landing]
    )
    targets, queue = trial.pairs.plan()
    before = trial.pairs.load(queue)[HOST]
    extra = {HOST: before}
    trial.apply(extra, targets, queue)
    assert extra[HOST]["previous_redirect"] is before
    assert extra[HOST]["measurement"]["page_outcome"] == ("excluded" if denied else "html")
    assert "private page text" not in json.dumps(extra)
    path = trial.OUT / (HOST + ".json.gz")
    bad = trial.pairs.sources._read(path)
    bad["result"]["previous_digest"] = "changed"
    path.write_bytes(gzip.compress(json.dumps(bad).encode()))
    with pytest.raises(ValueError, match="different original"):
        trial.apply({HOST: before}, targets, queue)


@pytest.mark.parametrize("rules_only", [False, True])
async def test_locale_canary_keeps_first_wave_separate(
    trial: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, rules_only: bool
) -> None:
    targets, _ = trial.pairs.plan()
    targets[HOST]["review_status"] = "eligible"
    monkeypatch.setattr(trial.pairs, "plan", lambda: (targets, {}))
    monkeypatch.setattr(trial.pairs, "load", lambda queue: {})
    monkeypatch.setattr(trial.pairs, "next_checkpoint", lambda queue, original: 0)
    monkeypatch.setattr(trial.pairs.sources, "OUT", tmp_path)
    monkeypatch.setattr(trial.pairs.panel, "OUT", tmp_path)
    monkeypatch.setattr(trial.pairs.recovery, "OUT", tmp_path / "recovery")
    rules = ROOT + "robots.txt"
    stage = "rules" if rules_only else "page"
    original: dict[str, Any] = dict(
        host=HOST,
        sample=HOST,
        source="crux-wave-1",
        at=OLD,
        rules_outcome="redirect" if rules_only else "parsed",
        page_outcome="not_attempted" if rules_only else "redirect",
    )
    original[stage + "_status"] = 302
    (tmp_path / "matrix.jsonl").write_text(json.dumps(original) + "\n")
    last = dict(
        url=rules if rules_only else ROOT,
        status=302,
        at=OLD,
        truncated=False,
        error="TooManyRedirects",
        redirect_stop="query_or_fragment",
    )
    requests = [last] if rules_only else [dict(url=rules, status=200), last]
    first = dict(
        result=dict(
            host=HOST,
            entry=ROOT,
            stage="crux",
            end="rules_unknown" if rules_only else "home",
            status=[r["status"] for r in requests],
            dispatch=[OLD] * len(requests),
        ),
        visits=[dict(host=HOST, requests=requests)],
    )
    source = tmp_path / (HOST + ".json.gz")
    source.write_bytes(gzip.compress(json.dumps(first).encode()))
    digest = hashlib.sha256(source.read_bytes()).hexdigest()
    monkeypatch.setattr(trial, "LOCALE_PIN", hashlib.sha256(digest.encode()).hexdigest())
    with pytest.raises(ValueError, match="first-visit"):
        trial.locale_jobs(targets, {HOST: "redirect"})

    seen = []

    class Transport(httpx.MockTransport):
        def __init__(self, pace: object) -> None:
            super().__init__(self.reply)
            self.dispatch: list[str] = []
            self.next_host = 0.0

        def reply(self, request: httpx.Request) -> httpx.Response:
            self.dispatch.append(datetime.now(UTC).isoformat())
            seen.append(str(request.url))
            if str(request.url) == last["url"]:
                return httpx.Response(302, headers={"location": "?lang=en#private"})
            if request.url.path == "/robots.txt":
                return httpx.Response(200, text="User-agent: *\nAllow: /")
            return httpx.Response(200, html="<p>private text</p>")

    recover = partial(trial.canary.runner.recover, transport_factory=Transport)
    monkeypatch.setattr(trial.canary.runner, "recover", recover)
    await trial.run(0, locale=True)
    assert not seen
    await trial.run(1, locale=True)
    await trial.run(1, locale=True)
    assert seen == (
        [rules, rules + "?lang=en", ROOT] if rules_only else [rules, ROOT, ROOT + "?lang=en"]
    )
    extra: dict[str, Any] = {}
    trial.apply(extra, targets, {})
    assert extra[HOST]["measurement"]["page_outcome"] == "html"
    assert "private" not in json.dumps(extra)
    with pytest.raises(ValueError, match="overlapping"):
        trial.apply(extra, targets, {})
    monkeypatch.setattr(trial, "LOCALE_PIN", "changed")
    with pytest.raises(ValueError, match="receipts changed"):
        trial.locale_jobs(targets, {})
