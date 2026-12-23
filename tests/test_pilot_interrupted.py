"""Interrupted claims are not evidence of a sent request or of permission to try again."""

import sqlite3
import time
from contextlib import closing
from dataclasses import replace
from datetime import UTC, datetime
from importlib import import_module
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

HOSTS = ["www.unsent.org", "a.org", "b.org", "c.org"]


@pytest.fixture
def pilot(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Any:
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1]))
    t = import_module("scripts.pilot_interrupted")
    p = t.pairs
    claim = time.time() - 120
    path = tmp_path / "pacing.db"
    with closing(sqlite3.connect(path, isolation_level=None)) as db:
        db.execute(
            "CREATE TABLE domain_politeness (domain TEXT PRIMARY KEY, updated_at REAL,"
            "next_allowed_at REAL, consecutive_failures INTEGER, circuit_until REAL)"
        )
        db.executemany(
            "INSERT INTO domain_politeness VALUES (?, ?, ?, 0, 0)",
            [(domain, claim + 10, claim + 60) for domain in [*HOSTS[1:], "previous.org"]],
        )
    original = {h: dict(end="lost_browser_batch", claimed=claim) for h in HOSTS}
    original["previous.org"] = dict(
        end="home",
        entry="https://www.previous.org/",
        dispatch=[datetime.fromtimestamp(claim - 15, UTC).isoformat()],
    )
    queue = dict.fromkeys(original, "screened_out")
    targets = {
        h: dict(host=h, url=f"https://{h}/", domain=h.removeprefix("www."), review_status=group)
        for h, group in queue.items()
    }
    monkeypatch.setattr(p, "plan", lambda: (targets, queue))
    monkeypatch.setattr(p, "expansion", lambda q: q)
    monkeypatch.setattr(p, "load", lambda q: original)
    monkeypatch.setattr(p, "next_checkpoint", lambda q, rows: len(q))
    monkeypatch.setattr(p, "OUT", tmp_path)
    monkeypatch.setattr(p.runner.first_wave, "OUT", tmp_path)
    monkeypatch.setattr(p.follow, "_paused", lambda: False)
    monkeypatch.setattr(t, "OUT", tmp_path / "recovery")
    monkeypatch.setattr(t, "SLOTS", (1, 2, 3, 4))
    monkeypatch.setattr(t, "WITNESSES", 1)
    for module in (p, t.canary):
        monkeypatch.setattr(module, "CONFIG", replace(module.CONFIG, politeness_db_path=path))
    monkeypatch.setattr(t.canary, "collect", lambda *a: pytest.fail("unexpected dispatch"))
    cease = tmp_path / "cease"
    cease.touch()
    monkeypatch.setattr(p.runner.pilot, "CEASE", cease)
    return t


@pytest.mark.parametrize(
    "change",
    [
        "DELETE FROM domain_politeness WHERE domain = 'previous.org'",
        "UPDATE domain_politeness SET updated_at = 0, next_allowed_at = 0 "
        "WHERE domain = 'previous.org'",
        "INSERT INTO domain_politeness VALUES ('unsent.org', 0, 0, 0, 0)",
        "UPDATE domain_politeness SET consecutive_failures = 1 WHERE domain = 'c.org'",
        "UPDATE domain_politeness SET circuit_until = 1 WHERE domain = 'b.org'",
        "DELETE FROM domain_politeness WHERE domain = 'a.org'",
    ],
)
async def test_missing_or_ambiguous_ledger_cannot_authorize_a_request(
    pilot: Any, change: str
) -> None:
    with closing(
        sqlite3.connect(pilot.pairs.CONFIG.politeness_db_path, isolation_level=None)
    ) as db:
        db.execute(change)
    with pytest.raises(ValueError):
        await pilot.run(1)
    assert not list(pilot.OUT.glob("*.json.gz"))


async def test_missing_file_is_not_recreated_and_changed_claim_is_rejected(
    pilot: Any, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    missing = tmp_path / "missing.db"
    for module in (pilot.pairs, pilot.canary):
        monkeypatch.setattr(module, "CONFIG", replace(module.CONFIG, politeness_db_path=missing))
    with pytest.raises(ValueError, match="pacing ledger"):
        await pilot.run(0)
    assert not missing.exists()
    pilot.pairs.load({})[HOSTS[0]]["end"] = "interrupted"
    with pytest.raises(ValueError, match="changed interruption"):
        await pilot.run(0)


async def test_only_unsent_first_then_full_day_after_last_reservation(
    pilot: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    attempted = []

    async def fake(target: Any, job: Any, pace: Any) -> dict[str, Any]:
        host = target["host"]
        attempted.append(host)
        return dict(
            host=host,
            stage=job["stage"],
            end="rules_unknown",
            entry=job["entry"],
            stops=[],
            dispatch=[],
            status=[403],
            previous_digest=job["digest"],
            measurement=dict(
                source=job["stage"], sample=host, rules_status=403, at=datetime.now(UTC).isoformat()
            ),
        )

    monkeypatch.setattr(pilot.canary, "collect", fake)
    await pilot.run(0)
    assert not attempted and not pilot.OUT.exists()
    with pytest.raises(SystemExit, match="cooling"):
        await pilot.run(4)
    await pilot.run(1)
    await pilot.run(1)
    assert attempted == HOSTS[:1]
    targets, queue = pilot.pairs.plan()
    claimed = pilot.pairs.load(queue)[HOSTS[0]]["claimed"]
    before = dict(
        group="lost_browser_batch",
        measurement=dict(at=datetime.fromtimestamp(claimed, UTC).isoformat(), source="claim_only"),
    )
    extra: dict[str, Any] = {HOSTS[0]: before}
    pilot.apply(extra, targets, queue)
    assert extra[HOSTS[0]]["previous_loss"] is before
    assert extra[HOSTS[0]]["measurement"]["rules_status"] == 403
    monkeypatch.setattr(pilot, "time", SimpleNamespace(time=lambda: claimed + 86459))
    with pytest.raises(SystemExit, match="cooling"):
        await pilot.run(4)
    monkeypatch.setattr(pilot, "time", SimpleNamespace(time=lambda: claimed + 86461))
    await pilot.run(4)
    assert attempted == HOSTS


async def test_original_opt_out_is_never_contacted(pilot: Any) -> None:
    pilot.pairs.runner.pilot.CEASE.write_text("unsent.org")
    with pytest.raises(SystemExit, match="paused"):
        await pilot.run(1)


@pytest.mark.parametrize("status", [None, 429, 503])
async def test_transport_or_pacing_error_stops_even_after_restart(
    pilot: Any, monkeypatch: pytest.MonkeyPatch, status: int | None
) -> None:
    attempts = []

    async def failure(target: Any, job: Any, pace: Any) -> dict[str, Any]:
        attempts.append(target["host"])
        return dict(
            host=target["host"],
            stage=job["stage"],
            entry=job["entry"],
            previous_digest=job["digest"],
            end="home",
            dispatch=[],
            status=[200, status],
            measurement={},
        )

    monkeypatch.setattr(pilot.canary, "collect", failure)
    monkeypatch.setattr(pilot, "time", SimpleNamespace(time=lambda: time.time() + 86400))
    for _ in range(2):
        with pytest.raises(SystemExit, match="Inspect"):
            await pilot.run(4)
    assert attempts == HOSTS[:1]
