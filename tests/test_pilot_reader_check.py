"""Small reader checks must be single, identical-document comparisons."""

from importlib import import_module
from pathlib import Path
from types import ModuleType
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
