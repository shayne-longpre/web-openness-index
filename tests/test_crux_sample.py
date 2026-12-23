"""Chrome origin selection and the overlap check never require live sites."""

import io
import json
import tarfile
from importlib import import_module
from pathlib import Path
from typing import Any

import pytest


@pytest.fixture
def panel(monkeypatch: pytest.MonkeyPatch) -> Any:
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1]))
    return import_module("scripts.crux_sample")


def test_source_ties_and_unequal_inclusion_probabilities(panel: Any) -> None:
    rows = [(1000, f"https://{x}.org") for x in "abc"]
    rows += [(5000, "https://www.d.org"), (10000, "https://d.org")]
    rows += [(5000, "https://e.org"), (5000, "https://www.e.org")]
    rows += [(5000, "https://www.e.org"), (5000, "https://login.e.org")]
    rows += [(1000, x) for x in ("http://f.org", "https://g.org/path", "https://co.uk")]
    sampled, sizes = panel.sample(rows, quotas={1000: 1, 10000: 2})
    assert sizes == {1000: 3, 10000: 2}
    assert sampled == panel.sample(reversed(rows), quotas={1000: 1, 10000: 2})[0]
    assert sampled[0]["probability"] == pytest.approx(1 / 3)
    assert {r["url"] for r in sampled[1:]} == {"https://www.d.org/", "https://e.org/"}
    assert all(r["probability"] == 1 and len(r["origin_buckets"]) == 2 for r in sampled[1:])
    with pytest.raises(ValueError, match="insufficient"):
        panel.sample(rows, quotas={1000: 4})


def test_private_tenants_and_exact_origin_only(panel: Any) -> None:
    selected, _ = panel.sample(
        [(1000, "https://a.github.io"), (1000, "https://www.b.github.io")],
        quotas={1000: 2},
    )
    assert {s["domain"] for s in selected} == {"a.github.io", "b.github.io"}
    page = {"status": [200, 200], "rules": "parsed", "home": {"result": "html"}}
    rows = [
        {**page, "host": "b.github.io"},  # Not the chosen host.
        {**page, "host": "a.github.io", "landing": "/es/"},
        {**page, "host": "a.github.io", "landing": "/es/"},
        {"host": "www.b.github.io", "status": [None]},
    ]
    assert panel.compare(selected, rows) == {"any_reply": 1, "rules": 1, "html": 1, "root_html": 0}


def test_wrong_export_fails_before_decompression(panel: Any, tmp_path: Path) -> None:
    for rank in panel.site_frame.CRUX_BANDS:
        (tmp_path / f"{rank}.txt.xz").write_bytes(b"not a valid archive")
    with pytest.raises(ValueError, match="unexpected Chrome"):
        list(panel.origins(tmp_path))


def test_hold_lists_follow_nested_includes_once_without_executing_patterns(
    panel: Any, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    path = tmp_path / "list.tar"
    with tarfile.open(path, "w") as archive:
        for name, body in {
            "category-porn": b"include:one\nroot.org # comment\n",
            "one": b"include:two\nfull:WWW.Sub.org\nregexp:.*\n",
            "two": b"include:one\ndomain:nested.org @tag\n",
            "unrelated": b"not-flagged.org\n",
        }.items():
            entry = tarfile.TarInfo(f"snapshot/data/{name}")
            entry.size = len(body)
            archive.addfile(entry, io.BytesIO(body))
    with pytest.raises(ValueError, match="unexpected community archive"):
        panel.community_holds(path)
    monkeypatch.setattr(panel, "COMMUNITY_SHA", panel.digest(path))
    assert panel.community_holds(path) == {"root.org", "www.sub.org", "nested.org"}


def test_no_new_comparison_site_is_approved(
    panel: Any, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # The real files are private; skip only this end-to-end check on a fresh checkout.
    if (
        not panel.first_wave.PLAN.exists()
        or not (panel.wave_followup.OUT / "recovered.jsonl").exists()
    ):
        pytest.skip("requires pinned local wave captures")
    out, report = tmp_path / "sample.json", tmp_path / "coverage.json"
    monkeypatch.setattr(panel, "OUTPUT", out)
    monkeypatch.setattr(panel, "REPORT", report)
    panel.main()
    plan = json.loads(out.read_bytes())
    assert plan["live_approved"] is False
    assert len({t["domain"] for t in plan["targets"]}) == plan["size"] == 1000
    assert all(
        t["review_status"] in {"needs_review", "archive_only", "opt_out"} for t in plan["targets"]
    )
    counts = json.loads(report.read_bytes())
    assert counts["sample_sha256"] == panel.digest(out)
    assert counts["exact_reviewed_pairs"] == 8
    assert counts["exact_host_overlap"] == 9
    assert sum(bool(t["hold_sources"]) for t in plan["targets"]) == 55
