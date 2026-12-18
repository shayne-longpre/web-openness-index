"""Classification is a study facet, never an access finding or a crawl instruction."""

import json
from pathlib import Path

import pytest

from web_openness.domain_labels import DomainLabel, load_labels

ENTRY = {
    "host": "example.org",
    "kind": "site",
    "function": "publisher",
    "topic": "news",
    "basis": "Example Daily newspaper",
    "evidence": "recognition",
}


def test_owner_or_topic_alone_does_not_confirm_both_facets() -> None:
    owner = {**ENTRY, "evidence": "association", "reference": "https://directory.test/org"}
    for change in (
        {},
        {"directory": "General"},
        {"directory": "Technology"},
        {"directory": "News & Media", "function": "software"},
        {"directory": "News & Media", "topic": "science"},
        {"directory": "News & Media", "hold": True},
    ):
        row = DomainLabel.model_validate({**owner, **change})
        assert row.facets() == {"candidate_kind": "site", "label_status": "candidate"}
    matched = DomainLabel.model_validate({**owner, "directory": "News & Media"})
    assert matched.facets()["reviewed_topic"] == "news"
    assert matched.facets()["reviewed_function"] == "publisher"
    assert matched.status == "agreement"
    assert "reviewed_topic" not in matched.model_copy(update={"evidence": "legacy"}).facets()


@pytest.mark.parametrize(
    "change",
    [
        {"host": "EXAMPLE.org"},
        {"host": "https://example.org/"},
        {"evidence": "role"},
        {"function": "allow"},
        {"reference": "https://name:password@directory.test/"},
    ],
)
def test_reject_invalid_or_unsourced_annotations(tmp_path: Path, change: dict[str, str]) -> None:
    path = tmp_path / "sample.jsonl"
    path.write_text(json.dumps({**ENTRY, **change}))
    with pytest.raises(ValueError):
        load_labels(path)
    path.write_text((json.dumps(ENTRY) + "\n") * 2)
    with pytest.raises(ValueError, match="one annotation"):
        load_labels(path)


def test_wikidata_is_context_not_an_automatic_label(monkeypatch: pytest.MonkeyPatch) -> None:
    from importlib import import_module

    import httpx

    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1]))
    query = import_module("scripts.wikidata_labels")
    requests = []

    def serve(request: httpx.Request) -> httpx.Response:
        assert request.url.host == "query.wikidata.org"
        requests.append(request)
        return httpx.Response(
            200,
            json={
                "results": {
                    "bindings": [
                        {
                            "url": {"value": "https://www.example.org/"},
                            "entity": {"value": "http://www.wikidata.org/entity/" + q},
                            "description": {"value": description},
                        }
                        for q, description in (("Q1", "publisher"), ("Q2", "defunct bank"))
                    ]
                }
            },
        )

    with httpx.Client(transport=httpx.MockTransport(serve)) as client:
        rows = list(query.statements(client, ["www.example.org", "example.org"]))
        assert [row["item"] for row in rows] == ["Q1", "Q2"]
        assert {row["host"] for row in rows} == {"www.example.org"}
        with pytest.raises(ValueError):
            list(query.statements(client, ["example.org/>"]))
        assert len(requests) == 1


def test_wave_review_and_independent_sample_are_reproducible() -> None:
    from collections import Counter

    from web_openness.frame import selection_key
    from web_openness.site_catalog import digest

    folder = Path(__file__).resolve().parents[1] / "validation"
    source = folder / "wave-1-labels.jsonl"
    data = json.loads((folder / "wave-1-review.json").read_bytes())
    rows = load_labels(source)
    assert data["sources"]["labels"] == digest(source)
    counts = Counter(row.status for row in rows.values())
    counts["unknown"] = data["sample_size"] - len(rows)
    assert counts == data["label_status"]
    supported = {h: r for h, r in rows.items() if "reviewed_topic" in r.facets()}
    assert (
        len(supported)
        == data["supported"]
        == sum(band["supported"] for band in data["by_band"].values())
    )
    for kind in ("site", "shared", "infrastructure"):
        assert data["by_kind"][kind] == {
            "total": sum(row.kind == kind for row in rows.values()),
            "supported": sum(row.kind == kind for row in supported.values()),
        }
    check = data["wikidata_spot_check"]
    pool = [
        h
        for h, row in supported.items()
        if row.kind == "site"
        and h not in check["subsequent_reference_additions"]
        and (not row.reference or row.reference.host != "www.wikidata.org")
    ]
    assert len(pool) == check["eligible_sites"]
    assert (
        list(check["results"]) == sorted(pool, key=lambda h: selection_key(check["seed"], h))[:108]
    )
    assert Counter(x["comparison"] for x in check["results"].values()) == {
        "compatible": 56,
        "inconclusive": 14,
        "no_match": 38,
    }
    for result in check["results"].values():
        assert bool(result["items"]) == (result["comparison"] != "no_match")
