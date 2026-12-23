"""Small reader checks must be single, identical-document comparisons."""

import hashlib
from datetime import UTC, datetime, timedelta
from importlib import import_module
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any

import pytest


@pytest.fixture
def check(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1]))
    return import_module("scripts.pilot_reader_check")


def record() -> dict[str, Any]:
    desktop = dict(complete=True, same_text=True, sha256="page", visible_text_chars=80)
    pair = dict(
        complete=True, sha256="page", crawler_at="now", desktop=desktop, visible_text_chars=80
    )
    return dict(
        pair=pair,
        dispatch=["a", "b"],
        status=[200, 200],
        measurement=dict(html_sha256="page", at="now"),
    )


def test_both_browsers_must_match_the_visit(check: ModuleType) -> None:
    item = record()
    assert check.summary({"a": item})["complete"] == 1
    item["pair"]["desktop"]["sha256"] = "other"
    with pytest.raises(ValueError, match="same response"):
        check.summary({"a": item})
    item["pair"]["sha256"] = "other"
    with pytest.raises(ValueError, match="same response"):
        check.summary({"a": item})


def test_blank_missing_and_partial_pairs_do_not_count_as_success(check: ModuleType) -> None:
    item = record()
    item["pair"]["visible_text_chars"] = 0
    item["pair"]["desktop"].update(complete=False, visible_text_chars=0)
    results = {"a": item, "b": dict(dispatch=["t"], status=[429])}
    totals = check.summary(results)
    assert (totals["sites"], totals["requests"], totals["limited"]) == (2, 3, 1)
    assert totals["matched"] == 1
    assert totals["equal"] == totals["comparable"] == totals["complete"] == 0


def test_complete_flag_does_not_override_blocked_styles(check: ModuleType) -> None:
    item = record()
    item["pair"]["desktop"]["blocked"] = dict(stylesheet=1)
    assert check.summary({"a": item})["complete"] == 0


@pytest.mark.parametrize(
    ("reviewed", "link", "allowed"),
    [
        ("https://example.org/main.css?v=5", "/main.css?v=5", True),
        ("https://example.org/main.css?v=5", "/main.css?v=6", False),
        ("https://cdn.example.org/main.css", "https://cdn.example.org/main.css", False),
        ("https://example.org/app.js", "/main.css", False),
    ],
)
async def test_only_newly_declared_reviewed_style_can_load(
    check: ModuleType, monkeypatch: pytest.MonkeyPatch, reviewed: str, link: str, allowed: bool
) -> None:
    monkeypatch.setattr(check, "STYLE_PIN", hashlib.sha256(reviewed.encode()).hexdigest())

    async def observe(*args: Any, **kwargs: Any) -> dict[str, Any]:
        return kwargs

    monkeypatch.setattr(check.pairs.PairedBrowser, "observe", observe)
    page = SimpleNamespace(
        requested_url="https://example.org/",
        text=f'<link rel="stylesheet" href="{link}"><script src="/app.js"></script>',
    )
    actual = await check._OneStyle().observe(page, None, max_assets=6, expanded_assets=True)
    assert actual["cached_urls"] == ({reviewed} if allowed else set())
    assert actual["max_assets"] == 1


def test_recovery_must_match_an_aged_successful_landing(
    check: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    host = "example.org"
    root = "https://" + host + "/"
    path = tmp_path / (host + ".json.gz")
    path.write_bytes(b"reviewed")
    monkeypatch.setattr(check, "RECOVERY_PIN", hashlib.sha256(path.read_bytes()).hexdigest())
    monkeypatch.setattr(check.pairs.recovery, "OUT", tmp_path)
    monkeypatch.setattr(
        check.pairs.recovery, "plan", lambda: {host: dict(sources=["missing"], entry=root)}
    )
    target = {host: dict(host=host, url=root, review_status="prior_sample")}
    old = datetime.now(UTC) - timedelta(days=2)
    page = dict(url=root, status=200, at=old.isoformat(), truncated=False, error=None)
    rules = dict(page, url=root + "robots.txt")
    saved = dict(
        result=dict(host=host), visits=[dict(host=host, end="home", requests=[rules, page])]
    )
    monkeypatch.setattr(check.pairs.sources, "_read", lambda p: saved)
    assert check.reviewed_recovery(target, {})[host]["at"] == old
    with pytest.raises(ValueError, match="unreviewed"):
        check.reviewed_recovery(target, {host: "claimed"})
    for change in (
        dict(at=datetime.now(UTC).isoformat()),
        dict(status=403),
        dict(url=root + "else"),
    ):
        with monkeypatch.context() as patch:
            for k, v in change.items():
                patch.setitem(page, k, v)
            with pytest.raises(ValueError, match="unreviewed"):
                check.reviewed_recovery(target, {})
    path.write_bytes(b"new receipt")
    with pytest.raises(ValueError, match="changed"):
        check.reviewed_recovery(target, {})


def test_no_unbound_too_fast_or_over_budget_recovery(
    check: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    old = datetime.now(UTC) - timedelta(days=2)
    times = [(old + timedelta(days=1, seconds=n)).isoformat() for n in (1, 11, 21)]
    row = record()
    row.update(previous_at=old.isoformat(), rules_hops=0, dispatch=times, status=[200] * 3)
    monkeypatch.setattr(check, "RECOVERY", tmp_path)
    monkeypatch.setattr(check.pairs, "expansion", lambda q: q)
    monkeypatch.setattr(check, "reviewed_recovery", lambda t, q: {"a": dict(at=old)})
    monkeypatch.setattr(check, "_load", lambda *args: {"a": row})
    assert check.load_recovery({}, {}) == {"a": row}
    for change in (
        dict(previous_at="wrong"),
        dict(rules_hops=1),
        dict(dispatch=[times[0], times[0], times[2]]),
        dict(dispatch=times[:2]),
        dict(status=[200] * 4),
    ):
        with monkeypatch.context() as patch:
            for k, v in change.items():
                patch.setitem(row, k, v)
            with pytest.raises(ValueError, match="unexpected recovery"):
                check.load_recovery({}, {})
