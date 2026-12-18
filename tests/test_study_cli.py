"""Exercise the offline study command with a tiny catalog and an unfinished wave."""

import json
import shlex
import sqlite3
import sys
from collections.abc import Callable
from contextlib import closing
from importlib import import_module
from pathlib import Path
from typing import Any

import pytest

from web_openness.site_catalog import _SCHEMA, add_site, digest

Run = Callable[[str], dict[str, Any]]


@pytest.fixture
def run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> Run:
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1]))
    study = import_module("scripts.study")
    monkeypatch.chdir(tmp_path)
    hosts = ["www.example.org", "a.github.io", "github.io", "example.de", "example.net"]
    with closing(sqlite3.connect("catalog.db")) as db:
        db.executescript(_SCHEMA)
        db.execute("INSERT INTO source VALUES('fixture','url','hash')")
        for rank, host in enumerate(hosts, 1):
            add_site(db, host, "fixture", "1")
            db.execute("INSERT INTO measure VALUES(?,'tranco',?,'fixture','1')", (host, rank))
        db.executemany(
            "INSERT INTO measure VALUES(?,'c4_tokens',?,'fixture','1')",
            zip(hosts[:4], (2, 3, 0, 4), strict=True),
        )
        add_site(db, "example.org", "fixture", "1")
        db.executemany(
            "INSERT INTO label VALUES(?,'topic',?,'raw','fixture','1')",
            [("www.example.org", "news"), ("example.org", "shopping")],
        )
        db.commit()
    visits = {"example.org": 30, "a.github.io": 10, "github.io": 60, "example.de": 0}
    Path("visits.json").write_text(
        json.dumps({"period": "2026-11", "source": "fixture", "domains": visits})
    )
    # No record at all for github.io. A missing visit is not evidence of permission.
    rows = [
        {
            "host": hosts[0],
            "root_excludes": ["gptbot"],
            "home": {"profile": {"format": ["image", "text"]}},
        },
        {"host": hosts[1], "root_excludes": [], "home": {"profile": {"format": ["text"]}}},
        {"host": hosts[3], "root_excludes": ["claudebot"]},
        {"host": hosts[4], "root_excludes": ["googlebot"]},
    ]
    Path("wave.jsonl").write_text("".join(json.dumps(row) + "\n" for row in rows))

    def invoke(args: str) -> dict[str, Any]:
        monkeypatch.setattr(sys, "argv", ["study", "--db", "catalog.db", *shlex.split(args)])
        study.main()
        return dict(json.loads(capsys.readouterr().out))

    return invoke


def test_visits_plan_excludes_zero_and_preserves_tenant_and_provenance(run: Run) -> None:
    args = "--visits visits.json plan plan.json --metric visits --size 3 --seed test --design top"
    summary = run(args)
    plan = json.loads(Path("plan.json").read_text())
    assert summary["frame_size"] == 3
    assert summary["sources"]["visits"] == digest(Path("visits.json"))
    assert [(t["host"], t["score"]) for t in plan["targets"]] == [
        ("github.io", 60),
        ("example.org", 30),
        ("a.github.io", 10),
    ]
    assert plan["targets"][1]["labels"]["topic"] == ["shopping"]
    with pytest.raises(FileExistsError):
        run(args)
    with pytest.raises(ValueError, match="plan"):
        run("--visits visits.json report wave.jsonl --plan plan.json")


def test_missing_planned_rows_stay_unknown_and_common_uses_only_shared_exposure(run: Run) -> None:
    plan = run("plan plan.json --size 5 --seed v1")
    args = (
        "--visits visits.json report wave.jsonl --plan plan.json --weights equal visits c4_tokens"
    )
    report = run(args)
    assert report["sources"]["plan"] == digest(Path("plan.json"))
    assert report["sources"]["selection"] == plan["sources"]
    assert report["sources"]["visits"] == digest(Path("visits.json"))
    table = report["groups"]["all"]
    assert table["equal"]["units"] == 5 and table["equal"]["observed"] == 4
    assert table["equal"]["share"] == 0.5
    assert table["visits"] == {
        "units": 5,
        "observed": 2,
        "missing_weight": 1,
        "zero_weight": 1,
        "observed_mass": 0.4,
        "share": 0.75,
        "if_unknown_no": 0.3,
        "if_unknown_yes": 0.9,
    }
    assert table["c4_tokens"]["share"] == 6 / 9
    common = run(args + " --common")["groups"]["all"]
    assert {metric: row["units"] for metric, row in common.items()} == {
        "equal": 2,
        "visits": 2,
        "c4_tokens": 2,
    }
    assert common["visits"]["share"] == 0.75 and common["c4_tokens"]["share"] == 0.4


def test_groups_are_multilabel_and_never_borrow_sibling_annotations(run: Run) -> None:
    args = "report wave.jsonl --weights equal"
    formats = run(args + " --by format")["groups"]
    assert formats["text"]["equal"]["share"] == 0.5
    assert formats["image"]["equal"]["share"] == 1
    assert formats["unknown"]["equal"]["units"] == 2
    topics = run(args + " --by topic")["groups"]
    assert set(topics) == {"news", "unknown"}
    assert topics["news"]["equal"]["units"] == 1
    search = run(args + " --purpose search")
    assert search["groups"]["all"]["equal"]["share"] == 0.25


@pytest.mark.parametrize("duplicate", ["www.example.org", "other.example.org"])
def test_no_double_counting_a_host_or_domain(run: Run, duplicate: str) -> None:
    with Path("wave.jsonl").open("a") as wave:
        wave.write(json.dumps({"host": duplicate}) + "\n")
    with pytest.raises(ValueError, match="host"):
        run("report wave.jsonl")


def test_unrecognized_bot_does_not_count_as_allow(run: Run) -> None:
    Path("typo.jsonl").write_text('{"host":"example.net","root_excludes":["gtpbot"]}')
    with pytest.raises(ValueError, match="unknown crawler"):
        run("report typo.jsonl")


@pytest.mark.parametrize(
    "members",
    ['"example.org":1,"example.org":2', '"www.example.org":1', '"example.org":true'],
)
def test_invalid_visits_cannot_be_silently_merged(run: Run, members: str) -> None:
    Path("bad.json").write_text('{"period":"Nov","source":"test","domains":{' + members + "}}")
    with pytest.raises(ValueError, match=r"duplicate|canonical"):
        run("--visits bad.json report wave.jsonl --weights visits")


async def test_exact_page_report_accounts_for_two_stages_and_missing_pages(run: Run) -> None:
    import httpx

    from web_openness.config import ScanConfig
    from web_openness.pipeline import Scanner
    from web_openness.probes import RobotsProbe
    from web_openness.storage import write_snapshot

    def serve(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/robots.txt"
        return httpx.Response(200, text="User-agent: GPTBot\nDisallow: /stories/one")

    scanner = Scanner(
        ScanConfig(page_mode=True, request_delay_seconds=0, politeness_db_path=None),
        probes=(RobotsProbe(),),
        transport=httpx.MockTransport(serve),
    )
    first = "https://example.org/stories/one"
    second = "https://example.net/open"
    for url in (first, second):
        write_snapshot(await scanner.scan(url), Path("pages"))
    plan = {
        "targets": [
            {"host": "example.org", "probability": 0.5},
            {"host": "example.net", "probability": 1},
        ]
    }
    Path("domains.json").write_text(json.dumps(plan))
    panel = {
        "metric": "measured_pageviews",
        "selection": "uniform",
        "limit": 2,
        "targets": [
            {
                "host": "example.org",
                "eligible": 4,
                "page_probability": 0.5,
                "pages": [
                    {"url": first, "measured_pageviews": 5},
                    {"url": "https://example.org/stories/two", "measured_pageviews": 10},
                ],
            },
            {
                "host": "example.net",
                "eligible": 1,
                "page_probability": 1,
                "pages": [{"url": second, "measured_pageviews": 20}],
            },
        ],
    }
    Path("frame.json").write_text(json.dumps(panel))
    cmd = "page-report pages frame.json --plan domains.json"
    report = run(cmd)
    assert report["equal_page"]["share"] == 4 / 5
    weighted = report["measured_pageviews"]
    assert (weighted["share"], weighted["observed_mass"]) == (0.5, 0.5)
    assert (weighted["if_unknown_no"], weighted["if_unknown_yes"]) == (0.25, 0.75)
    write_snapshot(await scanner.scan("https://example.org/elsewhere"), Path("pages"))
    with pytest.raises(ValueError, match="unplanned page"):
        run(cmd)


def test_plan_pins_exact_host_review_without_changing_sample(run: Run) -> None:
    entry = {
        "host": "www.example.org",
        "kind": "site",
        "function": "publisher",
        "topic": "news",
        "basis": "Example Daily newspaper",
        "evidence": "recognition",
    }
    path = Path("review.jsonl")
    path.write_text(
        json.dumps({**entry, "directory": "News & Media"})
        + "\n"
        + json.dumps({**entry, "host": "github.io"})
    )
    run("plan baseline.json --size 5 --seed first")
    plan = run("--labels review.jsonl plan planned.json --size 5 --seed first")
    assert plan["sources"]["labels"] == digest(path)
    assert plan["label_status"] == {"agreement": 1, "unknown": 3, "candidate": 1}
    targets = json.loads(Path("planned.json").read_bytes())["targets"]
    for target in targets:
        target.pop("review", None)
    assert targets == json.loads(Path("baseline.json").read_bytes())["targets"]
    args = "report wave.jsonl --plan planned.json --weights equal"
    for facet, name in (("reviewed_function", "publisher"), ("reviewed_topic", "news")):
        groups = run(args + " --by " + facet)["groups"]
        assert groups[name]["equal"]["units"] == 1
        assert groups["unknown"]["equal"]["units"] == 4
    assert run(args + " --by label_status")["groups"]["candidate"]["equal"]["observed"] == 0
    path.write_text(json.dumps(entry))
    with pytest.raises(ValueError, match="labels differ"):
        run("--labels review.jsonl " + args + " --by reviewed_topic")


def test_strict_review_keeps_unconfirmed_hosts_in_denominator(run: Run) -> None:
    entry = {
        "host": "example.net",
        "kind": "site",
        "function": "publisher",
        "topic": "news",
        "basis": "Example Daily newspaper",
        "evidence": "recognition",
        "directory": "News & Media",
    }
    linked = {**entry, "host": "example.de", "evidence": "role", "reference": "https://ref.test/"}
    Path("labels.jsonl").write_text(json.dumps(entry) + "\n" + json.dumps(linked))
    args = "--labels labels.jsonl report wave.jsonl --weights equal --by reviewed_topic"
    assert run(args)["groups"]["news"]["equal"]["units"] == 2
    result = run(args + " --reference-only")
    assert result["reference_only"]
    assert result["groups"]["news"]["equal"]["units"] == 1
    assert result["groups"]["unknown"]["equal"]["units"] == 3
    with pytest.raises(SystemExit):
        run("report wave.jsonl --by function --reference-only")
