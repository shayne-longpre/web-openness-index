"""A claimed slot, a completed visit and an actual dispatch are different events."""

import gzip
import json
from datetime import UTC, datetime, timedelta
from importlib import import_module
from pathlib import Path
from typing import Any

import pytest


@pytest.fixture
def wave(monkeypatch: pytest.MonkeyPatch) -> Any:
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1]))
    return import_module("scripts.wave_audit")


def sample(n: int) -> dict[str, Any]:
    return {
        "size": n,
        "targets": [
            {"host": f"a{i}.example", "stratum": "head" if i < 2 else "rest"} for i in range(n)
        ],
    }


def save(
    folder: Path, i: int, end: str, codes: list[int | None], seconds: list[float], **overrides: Any
) -> Path:
    host = f"a{i}.example"
    records = [
        {
            "url": "https://" + host + ("/" if j else "/robots.txt"),
            "headers": {"content-type": "text/html" if j else "text/plain"},
            "text": "Private page" if j else "User-agent: *\nAllow: /",
            "status": status,
            "error": None,
            "truncated": False,
        }
        for j, status in enumerate(codes)
    ]
    if records:
        records[-1].update(overrides)
    times = [
        (datetime(2026, 12, 17, tzinfo=UTC) + timedelta(seconds=s)).isoformat() for s in seconds
    ]
    row = {"host": host, "dispatch": times, "end": end, "requests": records}
    dest = folder / (host + ".json.gz")
    dest.write_bytes(gzip.compress(json.dumps(row).encode()))
    return dest


def test_outcomes_and_coverage_gaps(wave: Any, tmp_path: Path) -> None:
    plan = sample(10)
    plan["targets"][1]["review"] = {"reviewed_function": "publisher"}
    save(tmp_path, 0, "home", [200, 200], [0, 10])
    save(tmp_path, 1, "home", [404, 200], [2.5, 12.5], text="", body_b64="Y2Fm6Q==")
    save(tmp_path, 2, "rules_unknown", [302], [5], error="TooManyRedirects")
    save(tmp_path, 3, "home", [410, 301], [7.5, 17.5])
    save(tmp_path, 4, "held_suffix", [], [])
    save(tmp_path, 5, "rules_unknown", [429], [20])
    save(tmp_path, 6, "excluded", [200], [85])
    save(tmp_path, 7, "home", [200, 200], [90, 100], headers={"cf-mitigated": "challenge"})
    save(tmp_path, 8, "home", [200, 200], [105, 115], truncated=True)
    (tmp_path / "STOP").touch()
    result = wave.audit(plan, tmp_path)
    assert result["recorded_fraction"] == 0.9 and result["stop_file"]
    assert result["total"]["pending"] == 1 and result["total"]["held"] == 1
    assert result["total"]["rules_known"] == 6
    assert result["home"] == {"html": 2, "truncated": 1, "redirect": 1, "challenge_or_ambiguous": 1}
    assert result["rules"]["redirect"] == 1 and result["rules"]["missing"] == 2
    assert result["total"]["rate_limited"] == result["http"]["429"] == 1
    assert result["by_stratum"]["head"]["html_without_prior_labels"] == 1
    assert result["min_global_gap_s"] == 2.5 and not result["short_global_gaps"]
    assert result["dispatches_logged"] == result["total"]["responses"] == 13
    assert "a0.example" not in json.dumps(result) and "Private" not in json.dumps(result)


def test_partial_and_corrupt_never_count_as_visits(wave: Any, tmp_path: Path) -> None:
    (tmp_path / "a0.example.json.gz").touch()
    cut = save(tmp_path, 1, "home", [200, 200], [0, 10])
    cut.write_bytes(cut.read_bytes()[:-3])
    (tmp_path / "a2.example.json.gz").write_bytes(b"not gzip")
    save(tmp_path, 3, "home", [200, 200], [22, 32], url="https://wrong.example/")
    save(tmp_path, 4, "interrupted", [], [40])
    result = wave.audit(sample(6), tmp_path)
    counts = result["total"]
    assert counts["partial"] == counts["pending"] == counts["empty_or_active"] == 1
    assert counts["invalid"] == 2 and counts["recorded"] == 1
    assert not result["http"] and result["dispatches_logged"] == 1
    assert result["end"] == {"interrupted": 1}
    with pytest.raises(ValueError, match="unplanned"):
        wave.audit(sample(2), tmp_path)
    with pytest.raises(ValueError, match="canonical"):
        wave.audit({"size": 2, "targets": sample(1)["targets"] * 2}, tmp_path)


def test_dispatch_times_not_statuses_measure_pacing(wave: Any, tmp_path: Path) -> None:
    save(tmp_path, 0, "home", [200, None], [0, 9.96], error="ReadTimeout")
    save(tmp_path, 1, "home", [200, 403], [1.5, 11.44])
    save(tmp_path, 2, "rules_unknown", [None], [], error="URLSafetyError")
    save(tmp_path, 3, "home", [200, 200], [20, 30])
    result = wave.audit(sample(4), tmp_path)
    assert result["total"]["short_host_gaps"] == 1
    assert result["short_global_gaps"] == 2
    assert result["dispatches_logged"] == 6 and result["total"]["responses"] == 5
    assert result["home"]["ReadTimeout"] == result["rules"]["URLSafetyError"] == 1
