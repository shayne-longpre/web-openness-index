"""A response replay must not invent bodies/protocols or silently use the network."""

import hashlib
import json
import runpy
from pathlib import Path

import httpx
import pytest

from web_openness.schema import load_domain_snapshot_json

replay = runpy.run_path(str(Path(__file__).resolve().parents[1] / "scripts/replay_validation.py"))[
    "replay"
]


def inputs(tmp_path: Path, *, bad_robots: bool = False) -> tuple[Path, Path]:
    body = "User-agent: *\nAllow: /"
    rows = [
        {
            "requested_url": "https://example.org/robots.txt",
            "final_url": "https://example.org/robots.txt",
            "status": 200,
            "error": None,
            "truncated": bad_robots,
            "text": body,
            "sha256": hashlib.sha256(body.encode()).hexdigest(),
            "headers": {},
        },
        {
            "requested_url": "https://example.org/",
            "final_url": "https://example.org/",
            "status": 200,
            "error": None,
            "truncated": True,
            "text": "omitted body",
            "sha256": "not-a-complete-body",
            "headers": {"server": "fixture", "content-encoding": "gzip", "content-length": "12345"},
            "cookie_names": ["__cf_bm"],
        },
    ]
    input_path = tmp_path / "inputs.json"
    input_path.write_text(json.dumps(rows))
    capture = tmp_path / "capture.json"
    capture.write_text(
        json.dumps(
            {
                "cases": [
                    {
                        "id": "one",
                        "target": "https://example.org/",
                        "snapshot": "unused",
                        "inputs": str(input_path),
                    }
                ]
            }
        )
    )
    labels = tmp_path / "labels.json"
    labels.write_text(
        json.dumps({"labels": [{"case": "one", "signal": "infrastructure.server_header"}]})
    )
    return capture, labels


async def test_header_replay_preserves_encoding_and_cookie_names_not_invented_protocol(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def no_network(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("replay attempted a real network request")

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", no_network)
    capture, labels = inputs(tmp_path)
    output = tmp_path / "output"
    await replay([capture], labels, output, response_only=True)
    manifest = json.loads((output / "capture.json").read_text())
    snapshot = load_domain_snapshot_json(Path(manifest["cases"][0]["snapshot"]).read_text())
    assert manifest["live_requests"] == 0
    assert snapshot.observations["infrastructure.server_header"].value == "fixture"
    assert snapshot.observations["infrastructure.content_encoding"].value == "gzip"
    assert snapshot.observations["infrastructure.response_cookie_fingerprints"].value == [
        "cloudflare:__cf_bm"
    ]
    assert snapshot.observations["network.http_version"].value is None
    assert snapshot.observations["network.http_version"].outcome.value == "error"
    assert "discarded" not in snapshot.model_dump_json()


async def test_response_replay_still_rejects_truncated_robots(tmp_path: Path) -> None:
    capture, labels = inputs(tmp_path, bad_robots=True)
    with pytest.raises(ValueError, match="faithfully replayed"):
        await replay([capture], labels, tmp_path / "output", response_only=True)
