from datetime import UTC, datetime
from importlib import import_module
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest


@pytest.fixture
def state(monkeypatch: pytest.MonkeyPatch) -> Any:
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1]))
    return import_module("scripts.pilot_state")


def test_restart_restores_dispatch_and_completed_rate_limit(
    state: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    receipt = tmp_path / "a.org.json.gz"
    receipt.touch()
    now = receipt.stat().st_mtime
    monkeypatch.setattr(state, "time", SimpleNamespace(time=lambda: now, monotonic=lambda: 100))
    pace = SimpleNamespace(directory=tmp_path, limits=0, interval=2.75)
    row = dict(
        end="home", status=[200], dispatch=[datetime.fromtimestamp(now - 1, UTC).isoformat()]
    )
    assert state.restore_pacing(pace, {"a.org": row}) == 0
    assert pace.next_start == pytest.approx(101.75)
    row["status"] = [429]
    state.restore_pacing(pace, {"a.org": row})
    assert pace.limits == 1 and pace.next_start == pytest.approx(160)
    (tmp_path / "b.org.json.gz").touch()
    with pytest.raises(SystemExit):
        state.restore_pacing(pace, {"b.org": row})


def test_restart_does_not_reset_consecutive_errors(state: Any) -> None:
    rows: dict[int, dict[str, Any]] = {
        i: dict(end="rules_unknown", status=[None], dispatch=[]) for i in range(10)
    }
    pace = SimpleNamespace(limits=0, interval=2.75)
    with pytest.raises(SystemExit):
        state.restore_pacing(pace, rows)
    rows[4]["status"] = [403]
    assert state.restore_pacing(pace, rows) == 5
