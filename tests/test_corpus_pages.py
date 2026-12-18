"""Offline page sampling; all URLs here are synthetic."""

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts import corpus_pages as pages

BASE = "https://press.test"


@pytest.fixture
def plan(tmp_path: Path) -> Path:
    path = tmp_path / "plan.json"
    path.write_text(json.dumps({"targets": [{"host": "press.test"}, {"host": "www.press.test"}]}))
    return path


@pytest.mark.parametrize(
    "url",
    [
        "http://press.test/a",
        "https://www.press.test/a",
        "https://press.test.evil.test/a",
        "https://private@press.test/a",
        "https://press.test:443/a",
        "https://127.0.0.1/a",
        *(
            BASE + s
            for s in (
                "/",
                "/articles/",
                "/a#b",
                "/a?b",
                "/a;sid",
                "/a/../b",
                "/%61",
                "/a//b",
                "/news/a.pdf",
                "/login/a",
                "/add-to-cart/1",
                "/account/1",
                "/command/reset-password",
                "/subscribe/",
                "/news/a" + "9" * 32,
            )
        ),
    ],
)
def test_conservative_exact_destinations(url: str) -> None:
    assert pages.candidate({"warc_url": url}, {"press.test"}) is None


def test_conflicting_metadata_does_not_impute_the_url() -> None:
    row = {"WARC-Target-URI": BASE + "/a.html", "url": "press.test/a.html"}
    assert pages.candidate(row, {"press.test"}) == ("press.test", BASE + "/a.html")
    row["url"] = BASE + "/b"
    assert pages.candidate(row, {"press.test"}) is None


def test_duplicates_add_bytes_not_draws(plan: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    rows = [
        {
            "text": txt,
            "metadata": {"warc_url": BASE + "/" + path, "weborganizer_max": "__label__" + topic},
        }
        for path, txt, topic in (
            ("a", "é", "health"),
            ("b", "abc", "law"),
            ("a", "π", "law"),
            ("c", "a", "law"),
        )
    ]
    monkeypatch.setattr(pages, "records", lambda _: iter(rows))
    panel = pages.shortlist(plan, plan.parent, seed="x", limit=2)
    found, missing = panel["targets"]
    assert found["page_probability"] == 2 / 3 and found["eligible"] == 3
    assert missing == {
        "host": "www.press.test",
        "page_probability": None,
        "eligible": 0,
        "pages": [],
    }
    rows.reverse()
    assert panel == pages.shortlist(plan, plan.parent, seed="x", limit=2)
    census = pages.shortlist(plan, plan.parent, seed="x", limit=5)["targets"][0]
    assert census["page_probability"] == 1 and census["pages"][:2] == found["pages"]
    top = pages.shortlist(plan, plan.parent, seed="x", limit=1, top=True)
    assert top["selection"] == "descriptive_top"
    assert top["targets"][0]["page_probability"] is None
    assert top["targets"][0]["pages"] == [
        {"url": BASE + "/a", "observed_text_bytes": 4, "archive_topics": ["health", "law"]}
    ]


def test_shard_digest_precedes_decompression(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(pages.dolma, "sample", lambda _: (1, ["data/bad.zst"]))
    (tmp_path / "bad.zst").write_bytes(b"tampered")
    with pytest.raises(ValueError, match="wrong file"):
        list(pages.records(tmp_path))


def test_local_views_cli_is_private_and_exclusive(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    plan, views, out = (tmp_path / name for name in ["pilot.jsonl", "views.json", "out.json"])
    plan.write_text('{"host":"press.test","other":"ignored"}' + "\n")
    data = {
        "source": "publisher",
        "period": "2026-01",
        "pages": [
            {"url": BASE + "/small", "views": 0},
            {"url": BASE + "/larger", "views": 17},
            {"url": BASE + "/auth", "views": 100},
        ],
    }
    views.write_text(json.dumps(data))
    monkeypatch.setattr(
        sys, "argv", ["corpus_pages", str(plan), str(out), "--views", str(views), "--top"]
    )
    pages.main()
    assert json.loads(capsys.readouterr().out) == {
        "hosts": 1,
        "covered": 1,
        "eligible": 2,
        "selected": 1,
    }
    assert out.stat().st_mode & 0o077 == 0
    result = json.loads(out.read_text())
    assert result["targets"][0]["pages"][0]["measured_pageviews"] == 17
    assert result["source"]["period"] == "2026-01"
    with pytest.raises(FileExistsError):
        pages.main()


@pytest.mark.parametrize("count", [True, -1, 2.5, None, "17", 0])
def test_bad_or_duplicate_view_counts(plan: Path, count: object) -> None:
    views = plan.parent / "views.json"
    row = {"url": BASE + "/a", "views": count}
    rows = [row, row] if count == 0 else [row]
    views.write_text(json.dumps({"source": "x", "period": "month", "pages": rows}))
    with pytest.raises(ValueError):
        pages.shortlist(plan, plan.parent, seed="x", limit=1, views=views)
