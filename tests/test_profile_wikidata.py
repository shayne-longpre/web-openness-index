"""Only exact, typed official websites can supply Wikidata directory evidence."""

import json
from importlib import import_module
from pathlib import Path
from types import ModuleType
from typing import Any, get_args

import httpx
import pytest

from web_openness.domain_labels import FUNCTIONS, TOPICS


@pytest.fixture
def wiki(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1]))
    return import_module("scripts.profile_wikidata")


def test_missing_first_and_opt_out_never_queried(wiki: ModuleType) -> None:
    def profile(domain: str, *, status: str = "eligible", **facets: str) -> dict[str, Any]:
        return dict(
            sample="www." + domain,
            domain=domain,
            review=status,
            labels={"function": None, "topic": None, **facets},
        )

    assert wiki.pending(
        [
            profile("filled.org", function="education", topic="education"),
            profile("held.org", status="opt_out"),
            profile("partial.org", topic="arts"),
            profile("unknown.org"),
        ]
    ) == [("www.unknown.org", "unknown.org"), ("www.partial.org", "partial.org")]
    with pytest.raises(ValueError, match="invalid profile"):
        wiki.pending([{**profile("site.org"), "sample": "other.org"}])


def test_exact_p856_p31_only_and_no_target_requests(wiki: ModuleType) -> None:
    binding = {
        "item": {"value": wiki.ENTITY + "Q123"},
        "url": {"value": "https://example.org/"},
        "type": {"value": wiki.ENTITY + "Q2001305"},
        "label": {"value": "TV channel"},
        "description": {"value": "Not a classification"},
    }

    def reply(request: httpx.Request) -> httpx.Response:
        assert request.url.host == "query.wikidata.org"
        query = request.url.params["query"]
        assert "wdt:P856" in query and "wdt:P31" in query and "description" not in query
        assert "<http://www.example.org>" in query and "<https://example.org/>" in query
        return httpx.Response(200, json={"results": {"bindings": [binding, binding]}})

    with httpx.Client(transport=httpx.MockTransport(reply)) as client:
        batch = [("www.example.org", "example.org")]
        data = wiki.query(client, batch)
        assert data["facts"] == [("example.org", "Q123", "Q2001305")]
        assert "Not a classification" not in json.dumps(data)
        binding["url"]["value"] = "https://example.org/other"
        with pytest.raises(ValueError, match="binding"):
            wiki.query(client, batch)


def test_exact_identity_and_no_guess_from_class_labels(wiki: ModuleType, tmp_path: Path) -> None:
    batch = dict(
        targets=[
            ["www.site.org", "site.org"],
            ["off.site.org", "site.org"],
            ["held.org", "held.org"],
        ],
        version="2026-12-19T00:00:00Z",
        types={"Q35127": "television channel"},
        facts=[
            ["www.site.org", "Q1", "Q35127"],  # website: unknown despite misleading text
            ["site.org", "Q2", "Q2001305"],  # useful function, unknown topic
            ["off.site.org", "Q3", "Q3220391"],
            ["held.org", "Q4", "Q2001305"],
        ],
    )
    targets = [
        dict(host="www.site.org", domain="site.org"),
        dict(host="held.org", domain="held.org", review_status="opt_out"),
    ]
    assert list(wiki.evidence_for(tmp_path, targets)) == []
    path = tmp_path / wiki.FILE
    path.write_text(json.dumps(batch))
    assert list(wiki.evidence_for(tmp_path, targets)) == [
        dict(
            host="site.org",
            function="media",
            topic=None,
            source="Wikidata",
            version=batch["version"],
            basis="directory",
            category="Q2",
            instance_of="Q2001305",
        )
    ]
    for function, topic in wiki.CLASSES.values():
        assert function is None or function in get_args(FUNCTIONS)
        assert topic is None or topic in get_args(TOPICS)
    path.write_text(json.dumps({**batch, "facts": [["other.org", "Q2", "Q2001305"]]}))
    with pytest.raises(ValueError, match="invalid cached"):
        list(wiki.evidence_for(tmp_path, targets))


def test_paced_batches_stop_on_refusal_and_never_overwrite(
    wiki: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    panel = tmp_path / "profiles.jsonl"
    panel.write_text(
        "\n".join(
            json.dumps(
                dict(
                    sample=f"press{i}.org",
                    domain=f"press{i}.org",
                    review="eligible",
                    labels={"function": None, "topic": None},
                )
            )
            for i in range(40)
        )
    )
    (tmp_path / "catalogs").mkdir()
    monkeypatch.setattr(wiki, "PANEL", panel)
    monkeypatch.setattr(wiki, "DATA", tmp_path)
    events: list[str | int] = []

    def reply(request: httpx.Request) -> httpx.Response:
        events.append(str(request.url.host))
        if len(events) == 1:
            return httpx.Response(200, json={"results": {"bindings": []}})
        return httpx.Response(429)

    client = httpx.Client
    monkeypatch.setattr(wiki.time, "sleep", events.append)
    monkeypatch.setattr(
        wiki.httpx,
        "Client",
        lambda **kwargs: client(transport=httpx.MockTransport(reply), **kwargs),
    )
    with pytest.raises(SystemExit, match="batch 2: 429"):
        wiki.collect()
    with pytest.raises(FileExistsError):
        wiki.collect()
    assert events == ["query.wikidata.org", 5, "query.wikidata.org"]
    saved = json.loads((tmp_path / "catalogs" / wiki.FILE).read_text())
    assert len(saved["targets"]) == 18 and saved["facts"] == []
