"""Account for sampling decisions, real absences, retries and overlapping waves."""

import gzip
import hashlib
import json
import os
from contextlib import nullcontext
from importlib import import_module
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

from web_openness.governance import CeaseList


@pytest.fixture
def update(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1]))
    return import_module("scripts.pilot_update")


def test_browser_traffic_counts_only_real_dispatches_in_the_reader_arm(update: ModuleType) -> None:
    start = "2026-12-22T20:00:"
    records = [
        dict(reader_run=True, dispatch=[start + "02.75Z"], status=[429]),
        dict(reader_run=True, dispatch=[start + "00Z", start + "10Z"], status=[200, 200, None]),
        dict(reader_run=False, dispatch=[start + "01Z"], status=[429]),
    ]
    assert update.reader_traffic(records) == dict(
        requests=3, limited=1, global_gap=2.75, site_gap=10
    )
    assert update.reader_traffic(records[:1])["site_gap"] is None


def test_topic_is_not_an_opt_out(update: ModuleType, tmp_path: Path) -> None:
    targets, rows, profiles = [], [], []
    for name, decision, label in [
        ("a.org", "archive_only", "adult"),
        ("b.org", "screened_out", "gambling"),
        ("c.org", "screened_out", "government"),
        ("d.org", "archive_only", None),
        ("e.org", "opt_out", None),
        ("f.org", "eligible", None),
        ("xcity.jp", "archive_only", "adult"),
    ]:
        targets.append(dict(host=name, domain=name, review_status=decision))
        row = dict(sample=name, domain=name, review=decision, outcome="challenge_or_ambiguous")
        rows.append(row)
        profiles.append(dict(row, labels=dict(function=label, topic=label)))
    path = tmp_path / "cease"
    path.write_text("d.org\n")
    q = update.pairs.jobs(targets, profiles, rows, {}, CeaseList.load(path))
    assert q == {"a.org": "adult", "b.org": "gambling", "c.org": "sensitive"}
    with pytest.raises(ValueError, match="mismatched"):
        update.pairs.jobs(targets, profiles[::-1], rows, {}, CeaseList.load(path))


def test_reviewed_retry_does_not_unlock_current_claims(
    update: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repair = update.recovery
    monkeypatch.setattr(repair.panel, "OUT", tmp_path)
    monkeypatch.setattr(repair.panel, "RETIRED", {"a.org"})
    target = {"host": "a.org", "review_status": "eligible"}
    row = dict(sample="a.org", review="eligible", outcome="interrupted", measured=0)
    claim = tmp_path / "a.org.json.gz"
    claim.touch()
    with pytest.raises(ValueError, match="day-old"):
        repair.gaps([target], [row])
    os.utime(claim, (1, 1))
    assert repair.gaps([target], [row]) == {"a.org": "interrupted"}
    for reason in ("rules_403", "rules_429", "rules_challenge_or_ambiguous", "rules_unrecognized"):
        assert not repair.gaps([target], [dict(row, outcome="rules_unknown", rules_gap=reason)])
    assert claim.exists() and not claim.stat().st_size


def test_do_not_splice_visits_into_complete_web_access(update: ModuleType) -> None:
    host = "example.org"
    at = "2026-12-20T12:00:00+00:00"
    fields = [k for k in update.KEYS if k != update.DNS_KEY]

    def visit(missing: str) -> dict[str, Any]:
        return dict(
            sample=host,
            domain=host,
            host=host,
            review="eligible",
            at=at,
            measured=len(fields) - 1,
            outcome="html",
            rules_outcome="missing",
            page_outcome="html",
            cells={
                k: {"status": "unknown" if k in {missing, update.DNS_KEY} else "no_evidence"}
                for k in update.KEYS
            },
        )

    base = visit(fields[0])
    new = visit(fields[1])
    row = dict(sample=host, domain=host, project=base, coverage={"any_dated": len(fields)})
    followup = {host: dict(group="comparison", measurement=new)}
    dns = {
        host: dict(
            host=host,
            at=at,
            cells={
                update.DNS_KEY: {"status": "observed"},
                "infrastructure.edge_provider": {"status": "observed", "value": ["example"]},
            },
        )
    }
    data = update.totals(list(update.merge([row], followup, dns)))
    assert data["combined"].total() == 37
    assert data["counts"]["ever_all"] == 1
    assert not data["counts"]["full"]
    assert "Not found or gone" in update.markdown(data)
    new["cells"][fields[1]] = {"status": "not_applicable", "reason": "no_link"}
    assert update.totals(list(update.merge([row], followup, dns)))["counts"]["full"] == 1
    assert not update.totals(list(update.merge([row], followup)))["counts"]["full"]
    del new["cells"][fields[1]]["reason"]
    assert not update.totals(list(update.merge([row], followup, dns)))["counts"]["full"]
    new["host"] = "unrelated.org"
    with pytest.raises(ValueError, match="invalid follow-up"):
        list(update.merge([row], followup))
    with pytest.raises(ValueError, match="outside sample"):
        list(update.merge([], followup))


def test_prior_dns_does_not_mask_transport_failure(update: ModuleType) -> None:
    target = {"host": "a.org", "review_status": "eligible"}
    row = dict(
        sample="a.org",
        review="eligible",
        outcome="rules_unknown",
        measured=1,
        rules_outcome="timeout",
        rules_gap="rules_ReadTimeout",
        at="2020-01-01T00:00:00+00:00",
    )
    gaps = update.recovery.gaps
    assert gaps([target], [row]) == {"a.org": "web_transport"}
    assert gaps(
        [target],
        [
            dict(
                row,
                rules_outcome="parsed",
                page_outcome="transport_error",
                outcome="RemoteProtocolError",
            )
        ],
    )
    for reason in ("rules_TLSError", "rules_RequestPolicyDenied", "rules_URLSafetyError"):
        assert not gaps([target], [dict(row, rules_outcome="transport_error", rules_gap=reason)])
    assert not gaps([target], [dict(row, at="2099-01-01T00:00:00+00:00")])
    for outcome in ("refused", "challenge", "missing", "rate_limited", "dns_error"):
        assert not gaps([target], [dict(row, rules_outcome=outcome)])


def test_paired_canaries_require_evidence_before_expanding(update: ModuleType) -> None:
    jobs = {str(i): "comparison" for i in range(110)}
    check = update.pairs.validate_budget
    receipts = {str(i): dict(end="home", status=[200, 200]) for i in range(50)}
    with pytest.raises(SystemExit, match="first 5"):
        check(jobs, {}, 25)
    check(jobs, receipts, 100)
    with pytest.raises(SystemExit, match="up to 50"):
        check(jobs, {"50" if i == "49" else i: r for i, r in receipts.items()}, 51)
    with pytest.raises(SystemExit, match="up to 50"):
        check(jobs, receipts, 101)
    receipts["49"] = dict(end="home", status=[200, 429])
    with pytest.raises(SystemExit, match="up to 50"):
        check(jobs, receipts, 51)


def test_outage_recovery_is_separate_and_only_for_unsent_requests(
    update: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pairs = update.pairs
    monkeypatch.setattr(pairs, "OUT", tmp_path)
    hosts = [f"h{i}.org" for i in range(5)]
    monkeypatch.setattr(pairs, "OUTAGE", hashlib.sha256("\n".join(hosts).encode()).hexdigest())
    jobs = dict.fromkeys(hosts, "archive_only")
    for h in hosts:
        row = dict(
            host=h,
            group=jobs[h],
            stage="paired",
            entry=f"https://{h}/",
            end="rules_unknown",
            dispatch=[],
            status=[None],
            measurement=dict(
                at="2026-12-20T19:44:40.321+00:00",
                rules_gap="rules_DNSNoAddress",
                page_outcome="not_attempted",
            ),
        )
        (tmp_path / f"{h}.json.gz").write_bytes(gzip.compress(json.dumps({"result": row}).encode()))
    records = pairs.load(jobs)
    changes: list[dict[str, Any]] = [
        dict(dispatch=["sent"]),
        dict(status=[403]),
        dict(measurement={}),
    ]
    for change in changes:
        with pytest.raises(ValueError, match="outage receipts"):
            pairs.outage_hosts({**records, h: dict(records[h], **change)})
    assert pairs.load(jobs, repair=True) == (jobs, {})
    directory = tmp_path / "dns-repair"
    directory.mkdir()
    claim = directory / f"{h}.json.gz"
    claim.touch()
    assert pairs.load(jobs, repair=True)[1][h]["end"] == "interrupted"
    new = dict(records[h], end="home", status=[200], dispatch=["sent"])
    claim.write_bytes(gzip.compress(json.dumps({"result": new}).encode()))
    merged = pairs.load(jobs)
    assert len(merged) == 5 and merged[h]["outage_recheck"] and merged[h]["status"] == [200]
    assert json.loads(gzip.decompress((tmp_path / claim.name).read_bytes()))["result"] == records[h]


def test_outage_gate_requires_five_finished_checks_and_four_replies(update: ModuleType) -> None:
    jobs = dict.fromkeys(map(str, range(100)), "archive_only")
    rows = {h: dict(end="home", status=[200], outage_recheck=int(h) >= 95) for h in jobs}
    gate = update.pairs.next_checkpoint
    rows["99"]["status"] = [None]
    assert gate(jobs, rows) == 100
    for change in (
        dict(status=[None]),
        dict(status=[429]),
        dict(end="error"),
        dict(end="interrupted"),
        dict(outage_recheck=False),
    ):
        with pytest.raises(SystemExit, match="five outage"):
            gate(jobs, {**rows, "98": dict(rows["98"], **change)})


def test_finish_checks_the_exact_prefix_and_preserves_health_gates(update: ModuleType) -> None:
    jobs = {str(i): "sensitive" for i in range(133)}
    advance = update.pairs.next_checkpoint
    rows = {str(i): dict(end="home", status=[200, 200]) for i in range(133)}
    prefix = dict(list(rows.items())[:100])
    assert advance(jobs, prefix) == 125
    assert advance(jobs, dict(list(rows.items())[:125])) == 133
    assert advance(jobs, rows) == 133
    with pytest.raises(SystemExit, match="gap"):
        advance(jobs, {k: v for k, v in rows.items() if k != "65"})
    with pytest.raises(SystemExit, match="up to 50"):
        advance(jobs, {**prefix, "99": dict(end="home", status=[429])})
    for i in range(89, 100):
        prefix[str(i)] = dict(end="rules_unknown", status=[None])
    with pytest.raises(SystemExit, match="up to 50"):
        advance(jobs, prefix)


def test_only_reviewed_claims_are_quarantined(
    update: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pairs = update.pairs
    monkeypatch.setattr(pairs, "OUT", tmp_path)
    jobs = dict.fromkeys((f"h{i}.org" for i in range(6)), "screened_out")
    stamps = []
    for h in list(jobs)[:4]:
        claim = tmp_path / (h + ".json.gz")
        claim.touch()
        os.utime(claim, (1, 1))
        stamps.append(f"{h}:{claim.stat().st_mtime_ns}")
    monkeypatch.setattr(pairs, "CRASH", hashlib.sha256("\n".join(stamps).encode()).hexdigest())
    (tmp_path / "h4.org.json.gz").touch()
    replay = tmp_path / "h5.org.json.gz"
    record = dict(
        host="h5.org",
        stage="paired",
        end="replay_error",
        error="TypeError",
        entry="https://h5.org/",
        reviewed_replay=True,
    )
    data = gzip.compress(json.dumps({"result": record}).encode())
    replay.write_bytes(data)
    assert not pairs.load(jobs)["h5.org"].get("reviewed_replay")
    monkeypatch.setattr(pairs, "REVIEWED_REPLAYS", {hashlib.sha256(data).hexdigest()})
    rows = pairs.load(jobs)
    assert rows["h5.org"]["reviewed_replay"]
    assert rows["h4.org"]["end"] == "interrupted"
    assert sum(r["end"] == "lost_browser_batch" for r in rows.values()) == 4
    os.utime(tmp_path / "h0.org.json.gz", (2, 2))
    assert all(r["end"] != "lost_browser_batch" for r in pairs.load(jobs).values())


def test_comparison_checkpoint_and_review_do_not_clear_new_errors(update: ModuleType) -> None:
    jobs = dict.fromkeys(map(str, range(330)), "archive_only")
    rows: dict[str, Any] = {h: dict(end="home", status=[200]) for h in list(jobs)[:252]}
    advance = update.pairs.next_checkpoint
    rows["251"].update(end="replay_error", reviewed_replay=True)
    assert advance(jobs, rows) == 271
    rows["251"]["status"] = [429]
    with pytest.raises(SystemExit, match="up to 50"):
        advance(jobs, rows)
    rows["251"] = dict(end="replay_error", status=[200])
    with pytest.raises(SystemExit, match="up to 50"):
        advance(jobs, rows)


def test_offline_status_distinguishes_active_claims_from_a_crash(
    update: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pairs = update.pairs
    jobs = dict.fromkeys(map(str, range(125)), "archive_only")
    rows = {h: dict(end="home", status=[200]) for h in list(jobs)[:100]}
    rows["99"] = dict(end="interrupted", status=[])
    monkeypatch.setattr(pairs, "OUT", tmp_path)
    monkeypatch.setattr(pairs.runner.first_wave, "OUT", tmp_path)
    monkeypatch.setattr(pairs.follow, "_paused", lambda: False)
    monkeypatch.setattr(pairs, "plan", lambda: ({}, jobs))
    monkeypatch.setattr(pairs, "expansion", lambda q: q)
    monkeypatch.setattr(pairs, "load", lambda q: rows)
    assert "idle: 99/125 follow-ups recorded, 1 interrupted, 25 unclaimed" in pairs.progress()
    assert not list(tmp_path.iterdir())
    with (tmp_path / ".lock").open("a") as lock:
        pairs.fcntl.flock(lock, pairs.fcntl.LOCK_EX)
        assert "active: 99/125 follow-ups recorded, 1 in flight" in pairs.progress()
    assert "Check the latest 50" in pairs.progress()
    (tmp_path / "STOP").touch()
    assert "STOP set" in pairs.progress()


@pytest.mark.parametrize("limited", [True, False])
async def test_finish_never_repeats_sites_and_checks_each_batch(
    update: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, limited: bool
) -> None:
    pairs = update.pairs
    queue = {f"h{i}.org": "archive_only" for i in range(129)}
    targets = {h: {"host": h} for h in queue}
    done: dict[str, Any] = {
        h: dict(end="home", status=[200], dispatch=[]) for h in list(queue)[:100]
    }
    seen: list[str] = []
    published: list[int] = []
    processes: list[int] = []

    async def collect(
        t: dict[str, str],
        kind: str,
        pace: Any,
        browser: Any,
        *,
        reuse: bool,
        max_assets: int,
        trial: bool,
        desktop: Any,
    ) -> dict[str, Any]:
        assert reuse and max_assets == 6 and desktop is None
        assert trial == (t["host"] == "h101.org")
        processes[-1] += 1
        assert t["host"] not in done and t["host"] not in seen
        seen.append(t["host"])
        return dict(end="home", status=[429 if limited and len(seen) == 7 else 200], dispatch=[])

    async def publish(enabled: bool) -> None:
        assert enabled
        published.append(len(seen))

    monkeypatch.setattr(pairs, "OUT", tmp_path / "pairs")
    monkeypatch.setattr(pairs.runner.first_wave, "OUT", tmp_path)
    monkeypatch.setattr(pairs.follow, "_paused", lambda: False)
    monkeypatch.setattr(pairs, "plan", lambda: (targets, queue))
    monkeypatch.setattr(pairs, "expansion", lambda q: q)
    monkeypatch.setattr(pairs, "load", lambda q: done)

    def browser(**kw: Any) -> Any:
        processes.append(0)
        return nullcontext()

    monkeypatch.setattr(pairs, "PairedBrowser", browser)
    monkeypatch.setattr(pairs, "collect_one", collect)
    monkeypatch.setattr(pairs, "trial_hosts", lambda q: {"h101.org"})
    monkeypatch.setattr(update, "report", publish)
    if limited:
        with pytest.raises(SystemExit, match="up to 50"):
            await pairs.run(0, remaining=True, finish=True)
        assert published == [25]
    else:
        await pairs.run(0, remaining=True, finish=True)
        assert published == [25, 29]
    assert len(seen) == len(set(seen)) == published[-1]
    assert max(processes) == 6 and sum(processes) == len(seen)
