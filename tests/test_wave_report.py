"""Exercise homepage evidence through saved responses, without crawling or changing the draw."""

import gzip
import json
from copy import deepcopy
from dataclasses import replace
from importlib import import_module
from pathlib import Path
from typing import Any

import httpx
import pytest

from web_openness.domain_labels import DomainLabel

TITLE = "<title>University of Example</title>"
BOTH = TITLE + '<meta name="description" content="Explore our online courses">'
CONFLICT = TITLE + '<meta name="description" content="Read breaking news">'
DECLARED = """<script type="application/ld+json">{"@context":"https://schema.org",
"@type":"School","url":"https://school.org/"}</script>"""


@pytest.fixture
def report(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Any:
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1]))
    module = import_module("scripts.wave_report")
    monkeypatch.setattr(module.first_wave, "OUT", tmp_path)
    return module


def prior(host: str, **changes: Any) -> DomainLabel:
    return DomainLabel.model_validate(
        {
            "host": host,
            "kind": "site",
            "function": "education",
            "topic": "education",
            "evidence": "recognition",
            "basis": "School directory",
            **changes,
        }
    )


async def capture(report: Any, host: str, html: str, **headers: str) -> Path:
    def reply(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            return httpx.Response(200, text="User-agent: *\nAllow: /")
        return httpx.Response(200, html=html, headers=headers)

    config = replace(report.first_wave.CONFIG, request_delay_seconds=0, politeness_db_path=None)
    row = await report.first_wave.pilot.visit(
        host, httpx.MockTransport(reply), None, {"host": host, "requests": []}, config=config
    )
    path: Path = report.first_wave.OUT / (host + ".json.gz")
    path.write_bytes(gzip.compress(json.dumps(row).encode()))
    return path


async def test_only_supported_pairs_enrich_a_copy(report: Any, tmp_path: Path) -> None:
    pages = {
        "school.org": DECLARED,
        "proposal.org": BOTH,
        "weak.org": TITLE,
        "unknown.org": TITLE,
        "contradiction.org": CONFLICT,
        "different.org": BOTH,
        "match.org": BOTH,
        "manual.org": BOTH,
        "old.org": BOTH,
        "shared.org": BOTH,
        "assets.org": BOTH,
        "empty.org": "<title>Welcome</title>",
    }
    annotations = [
        prior("proposal.org"),
        prior("weak.org"),
        prior("contradiction.org"),
        prior("different.org", function="publisher", topic="news", directory="News & Media"),
        prior("match.org", evidence="role", reference="https://ref.test/"),
        prior("manual.org", hold=True),
        prior("old.org", evidence="legacy"),
        prior("shared.org", kind="shared"),
        prior("assets.org", kind="infrastructure"),
    ]
    labels = {row.host: row for row in annotations}
    for host, html in pages.items():
        await capture(report, host, html)
    hosts = [*pages, "later.org"]
    plan: dict[str, Any] = {
        "size": len(hosts),
        "sources": {"labels": "original"},
        "targets": [
            {
                "host": host,
                "stratum": "tail",
                "probability": 0.1,
                "review": labels[host].facets() if host in labels else {},
            }
            for host in hosts
        ],
    }
    frozen = deepcopy(plan)
    results = report.Results(plan, labels, tmp_path)
    await results.load()
    results.publish()
    coverage = json.loads((tmp_path / "coverage.json").read_bytes())
    derived = json.loads((tmp_path / "augmented-plan.json").read_bytes())
    assert coverage["new_provisional_pairs"] == 2
    assert coverage["label_checks"] == {
        "homepage_pair": 1,
        "candidate_supported": 1,
        "hint": 2,
        "conflict": 2,
        "consistent": 1,
        "review_required": 4,
        "no_signal": 1,
    }
    assert plan == frozen and derived["sources"] == plan["sources"]
    assert derived["targets"][2:] == plan["targets"][2:]
    for i, status in enumerate(("homepage_pair", "candidate_supported")):
        review = derived["targets"][i]["review"]
        assert review["reviewed_topic"] == review["reviewed_function"] == "education"
        assert review["label_status"] == status
    assert sum(derived["label_status"].values()) == len(hosts)
    assert derived["label_status"]["reference"] == derived["label_status"]["agreement"] == 1
    output = (tmp_path / "results.jsonl").read_text()
    assert "University of Example" not in output
    assert [json.loads(line)["host"] for line in output.splitlines()] == list(pages)
    assert "later.org" not in results.rows


async def test_bad_receipts_and_challenges_do_not_propose_labels(
    report: Any, tmp_path: Path
) -> None:
    await capture(report, "challenge.org", BOTH, **{"cf-mitigated": "challenge"})
    broken = await capture(report, "corrupt.org", BOTH)
    row = json.loads(gzip.decompress(broken.read_bytes()))
    row["requests"][1]["text"] += "tampered"
    broken.write_bytes(gzip.compress(json.dumps(row).encode()))
    held = {"host": "skip.org", "end": "held_archive_only", "requests": [], "dispatch": []}
    (tmp_path / "skip.org.json.gz").write_bytes(gzip.compress(json.dumps(held).encode()))
    plan = {
        "size": 3,
        "targets": [
            {"host": h, "stratum": "one"} for h in ("challenge.org", "corrupt.org", "skip.org")
        ],
    }
    results = report.Results(plan, {}, tmp_path)
    await results.load()
    results.publish()
    assert results.rows["challenge.org"]["home"]["result"] == "challenge_or_ambiguous"
    assert results.rows["skip.org"]["end"] == "held_archive_only"
    assert all("label_check" not in row for row in results.rows.values())
    coverage = json.loads((tmp_path / "coverage.json").read_bytes())
    assert coverage["replay_errors"] == {"ValueError": 1}
    assert coverage["new_provisional_pairs"] == 0
    assert coverage["label_status"] == {"unknown": 3}
