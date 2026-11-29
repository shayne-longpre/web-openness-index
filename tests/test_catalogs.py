"""Reference HTTP contracts; no external services or credentials in tests."""

import csv
import json
import runpy
from pathlib import Path
from typing import Any

import httpx
import pytest

from web_openness.bots import DIRECTORY, DIRECTORY_TOKENS, category
from web_openness.catalogs import BotDirectory, ReferenceClient, parse_tranco
from web_openness.frame import build_selection_manifest


def bot(slug: str, patterns: list[str], categories: list[str] | None = None) -> dict[str, Any]:
    return {
        "slug": slug,
        "name": slug,
        "operator": None,
        "categories": categories or ["SEARCH_ENGINE_CRAWLER"],
        "userAgentPatterns": patterns,
    }


@pytest.fixture(autouse=True)
def no_wait(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("web_openness.catalogs.time.sleep", lambda _: None)


def test_directory_pagination_and_conservative_multi_category_lookup() -> None:
    calls = []
    rows = [
        bot(
            "one",
            ["ExampleBot", "Mozilla/5.0 (Example)", ".*RegexBot.*"],
            ["AI_CRAWLER", "NEW_CATEGORY"],
        ),
        bot("two", ["OtherBot", "Bot/1.0"]),
        bot("three", []),
    ]

    def respond(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        offset = int(request.url.params["offset"])
        return httpx.Response(
            200, json={"success": True, "result": {"bots": rows[offset : offset + 2]}}
        )

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        source = ReferenceClient(client, "TEST_ONLY_NOT_A_SECRET")
        directory = source.bots(page_size=2)
    assert [r.url.params["offset"] for r in calls] == ["0", "2"]
    assert all(r.headers["authorization"] == "Bearer TEST_ONLY_NOT_A_SECRET" for r in calls)
    assert set(directory.token_index()) == {"examplebot", "otherbot"}
    assert directory.token_index()["examplebot"].categories == ["AI_CRAWLER", "NEW_CATEGORY"]
    assert directory.token_index()["examplebot"].operator is None
    assert "TEST_ONLY" not in directory.model_dump_json()
    assert len(directory.response_sha256) == 2


def test_ambiguous_tokens_are_not_assigned_an_operator() -> None:
    directory = BotDirectory.model_validate(
        {
            "retrieved_at": "2026-11-28",
            "source_url": "test",
            "response_sha256": [],
            "bots": [bot("one", ["SharedBot", "FirstBot"]), bot("two", ["sharedbot"])],
        }
    )
    assert set(directory.token_index()) == {"firstbot"}


@pytest.mark.parametrize(
    "scenario", ["repeated", "budget", "empty", "bad_shape", "unsuccessful", "missing_categories"]
)
def test_incomplete_or_malformed_directory_never_succeeds(scenario: str) -> None:
    def respond(request: httpx.Request) -> httpx.Response:
        row = bot(
            "same" if scenario == "repeated" else request.url.params["offset"], ["ExampleBot"]
        )
        if scenario == "missing_categories":
            del row["categories"]
        rows: Any = (
            [] if scenario == "empty" else "not-a-list" if scenario == "bad_shape" else [row]
        )
        return httpx.Response(
            200, json={"success": scenario != "unsuccessful", "result": {"bots": rows}}
        )

    with (
        httpx.Client(transport=httpx.MockTransport(respond)) as client,
        pytest.raises(ValueError),
    ):
        ReferenceClient(client, "test").bots(page_size=1, max_pages=2)


@pytest.mark.parametrize("status", [301, 403, 429, 503])
def test_errors_and_redirects_stop_without_retry_or_credential_forwarding(status: int) -> None:
    calls = []

    def respond(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(
            status, headers={"Location": "https://elsewhere.invalid/", "Retry-After": "300"}
        )

    with (
        httpx.Client(transport=httpx.MockTransport(respond)) as client,
        pytest.raises(httpx.HTTPStatusError),
    ):
        ReferenceClient(client, "test").bots()
    assert len(calls) == 1
    assert calls[0].url.host == "api.cloudflare.com"


def test_byte_limit_and_origin_allowlist() -> None:
    calls = []

    def respond(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(200, content=b"x" * 20)

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        source = ReferenceClient(client, "test")
        with pytest.raises(ValueError, match="byte limit"):
            source._read("https://tranco-list.eu/test", limit=10)
        with pytest.raises(ValueError, match="supported origins"):
            source._read("https://tranco-list.eu.evil.invalid/test")
    assert len(calls) == 1 and "authorization" not in calls[0].headers


@pytest.mark.parametrize(
    "body",
    [
        b"2,example.org\n",
        b"1,example.org\n2,example.org\n",
        b"1,EXAMPLE.org\n",
        b"rank,domain\n",
        b"1,example.org,extra\n",
        b"1,https://example.org\n",
        b"",
    ],
)
def test_rejects_bad_or_short_tranco_data(body: bytes) -> None:
    with pytest.raises(ValueError):
        parse_tranco(body, limit=2)


def test_fixed_tranco_download_and_separate_cloudflare_rank_bucket() -> None:
    calls = []

    def respond(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        if request.url.path == "/api/lists/id/ABCDE":
            return httpx.Response(
                200,
                json={
                    "list_id": "ABCDE",
                    "available": True,
                    "download": "https://tranco-list.eu/download/ABCDE/1000000",
                },
            )
        if request.url.path.startswith("/download/"):
            return httpx.Response(200, content=b"1,example.org\n2,example.net\n")
        return httpx.Response(
            200,
            json={
                "success": True,
                "result": {
                    "details_0": {"bucket": "10000", "categories": []},
                    "meta": {"dateRange": []},
                },
            },
        )

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        source = ReferenceClient(client, "test")
        frame = source.tranco("ABCDE", limit=2)
        domain = source.domain("example.org")
    assert frame["rows"] == [
        {"rank": 1, "domain": "example.org"},
        {"rank": 2, "domain": "example.net"},
    ]
    assert len(frame["download_sha256"]) == 64
    assert "rank" not in domain["result"]["details_0"]
    assert domain["result"]["details_0"]["bucket"] == "10000"
    assert all("authorization" not in r.headers for r in calls[:2])
    assert calls[2].url.host == "api.cloudflare.com"


@pytest.mark.parametrize(
    "download",
    [
        "https://evil.invalid/data",
        "https://tranco-list.eu/download/OTHER/1000000",
        "http://tranco-list.eu/download/ABCDE/1000000",
    ],
)
def test_untrusted_tranco_download_is_not_followed(download: str) -> None:
    with httpx.Client(
        transport=httpx.MockTransport(
            lambda _: httpx.Response(
                200, json={"list_id": "ABCDE", "available": True, "download": download}
            )
        )
    ) as client:
        source = ReferenceClient(client)
        with pytest.raises(ValueError, match="download URL"):
            source.tranco("ABCDE", limit=1)
        assert source.requests == 1


def test_checked_in_directory_loads_without_network_and_preserves_supplement() -> None:
    assert len(DIRECTORY.bots) > 100
    assert DIRECTORY_TOKENS["gptbot"].operator == "OpenAI"
    assert category("DuckDuckBot") == "search_engine_crawler"
    assert category("Google-Extended") == "policy_token"
    assert category("UnlistedSyntheticExampleBot") == "unknown"


def test_unreviewed_frame_rows_cannot_silently_enter_a_sample(tmp_path: Path) -> None:
    path = tmp_path / "frame.csv"
    path.write_text(
        "domain,source,sector,geography,popularity_band,eligible,exclusion_reason\nexample.org,tranco:ABCDE,unassigned,global_or_unassigned,head,false,sector_not_reviewed\n"
    )
    manifest = build_selection_manifest(
        path, frame_version="ABCDE", code_revision="test", seed="test", per_stratum=1
    )
    assert manifest.selected_domains == ()
    assert manifest.payload["frame_domain_count"] == 1
    assert "TEST_ONLY" not in json.dumps(manifest.payload)


def test_frame_export_preserves_missing_lookup_and_unknown_rank(tmp_path: Path) -> None:
    write_frame = runpy.run_path(
        str(Path(__file__).resolve().parents[1] / "scripts/refresh_catalogs.py")
    )["write_frame"]
    manifest = {
        "list_id": "ABCDE",
        "rows": [{"rank": 1, "domain": "example.org"}, {"rank": 1001, "domain": "example.net"}],
        "cloudflare": [
            {
                "domain": "example.org",
                "result": {"details_0": {"categories": [], "bucket": "10000"}},
            }
        ],
    }
    output = tmp_path / "new"
    write_frame(manifest, output)
    with (output / "categories.csv").open() as handle:
        rows = list(csv.DictReader(handle))
    assert rows[0]["cloudflare_rank"] == ""
    assert rows[0]["cloudflare_bucket"] == "10000"
    assert rows[0]["lookup_status"] == "checked"
    assert rows[1]["lookup_status"] == "not_requested"
    selection = build_selection_manifest(
        output / "frame.csv",
        frame_version="ABCDE",
        code_revision="test",
        seed="test",
        per_stratum=1,
    )
    assert selection.selected_domains == ()
    with pytest.raises(FileExistsError):
        write_frame(manifest, output)


@pytest.mark.parametrize(
    "details",
    [
        {},
        {"categories": "Technology"},
        {"categories": [{"id": 1}]},
        {"categories": [], "rank": True},
        {"categories": [], "rank": 0},
        {"categories": [], "bucket": 1000},
    ],
)
def test_category_schema_changes_fail_instead_of_becoming_absence(details: dict[str, Any]) -> None:
    with httpx.Client(
        transport=httpx.MockTransport(
            lambda _: httpx.Response(200, json={"success": True, "result": {"details_0": details}})
        )
    ) as client:
        source = ReferenceClient(client, "test")
        with pytest.raises(ValueError):
            source.domain("example.org")


@pytest.mark.parametrize("payload", [[], None, {"success": True, "result": []}])
def test_invalid_top_level_response_is_a_controlled_failure(payload: object) -> None:
    with httpx.Client(
        transport=httpx.MockTransport(lambda _: httpx.Response(200, content=json.dumps(payload)))
    ) as client:
        source = ReferenceClient(client, "test")
        with pytest.raises(ValueError, match="successful result"):
            source.bots()


def test_refresh_pacing_has_a_minimum_even_if_zero_is_requested(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    waits: list[float] = []
    monkeypatch.setattr("web_openness.catalogs.time.monotonic", lambda: 100.0)
    monkeypatch.setattr("web_openness.catalogs.time.sleep", waits.append)
    with httpx.Client(
        transport=httpx.MockTransport(lambda _: httpx.Response(200, content=b"ok"))
    ) as client:
        source = ReferenceClient(client, delay=0)
        source._read("https://tranco-list.eu/one")
        source._read("https://tranco-list.eu/two")
    assert waits == [2.0]


def test_historical_four_character_tranco_id_and_final_empty_bot_page() -> None:
    def respond(request: httpx.Request) -> httpx.Response:
        if request.url.host == "tranco-list.eu":
            if "/api/" in request.url.path:
                return httpx.Response(
                    200,
                    json={
                        "list_id": "ABCD",
                        "available": True,
                        "download": "https://tranco-list.eu/download/ABCD/1000000",
                    },
                )
            return httpx.Response(200, content=b"1,example.org\n")
        rows = [bot("one", ["OneBot"])] if request.url.params["offset"] == "0" else []
        return httpx.Response(200, json={"success": True, "result": {"bots": rows}})

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        source = ReferenceClient(client, "test")
        assert source.tranco("ABCD", limit=1)["rows"] == [{"rank": 1, "domain": "example.org"}]
        assert len(source.bots(page_size=1, max_pages=2).bots) == 1
        assert source.requests == 4
