"""Local, single-member WARC fixtures. No archive or publisher requests."""

import base64
import gzip
import hashlib
import io
import json
from importlib import import_module
from pathlib import Path
from typing import Any

import pytest

pytest.importorskip("warcio")


@pytest.fixture
def reader(monkeypatch: pytest.MonkeyPatch) -> Any:
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1]))
    return import_module("scripts.pilot_warc")


def capture(
    *,
    url: str = "https://example.org/",
    body: bytes = b"<p>hello</p>",
    mime: str = "text/html",
    status: int = 200,
    extra: tuple[str, str] = ("Server", "demo"),
) -> tuple[bytes, dict[str, str]]:
    StatusAndHeaders = import_module("warcio.statusandheaders").StatusAndHeaders
    output = io.BytesIO()
    writer = import_module("warcio.warcwriter").WARCWriter(output, gzip=True)
    headers = [
        ("Content-Type", mime),
        ("Content-Length", str(len(body))),
        ("Set-Cookie", "session=secret; Secure"),
        ("X-Robots-Tag", "noindex"),
        ("X-Robots-Tag", "bot: nofollow"),
        ("WWW-Authenticate", "private challenge"),
        extra,
    ]
    writer.write_record(
        writer.create_warc_record(
            url,
            "response",
            payload=io.BytesIO(body),
            http_headers=StatusAndHeaders(f"{status} OK", headers, protocol="HTTP/1.1"),
            warc_headers_dict={"WARC-Date": "2026-12-14T13:44:00Z"},
        )
    )
    blob = output.getvalue()
    filename = "crawl-data/CC-MAIN-2026-51/segments/123.1/warc/CC-MAIN-20261214-00100.warc.gz"
    return blob, {
        "url": url,
        "timestamp": "20261214134400",
        "status": str(status),
        "mime": mime.partition(";")[0],
        "filename": filename,
        "offset": "11829",
        "length": str(len(blob)),
        "digest": base64.b32encode(hashlib.sha1(body, usedforsecurity=False).digest()).decode(),
    }


@pytest.mark.parametrize(
    "path, body, mime, status",
    [
        ("/", b"<p>hello</p>", "text/html", 200),
        ("/", b"<p>caf\xe9</p>", "text/html; charset=ISO-8859-1", 200),
        ("/robots.txt", b"User-agent: *\nDisallow: /", "text/plain", 200),
        ("/robots.txt", b"", "text/html", 404),
        ("/", b"Denied", "text/html", 403),
    ],
)
async def test_private_receipt_replays_exact_bytes(
    reader: Any, path: str, body: bytes, mime: str, status: int
) -> None:
    blob, entry = capture(url="https://example.org" + path, body=body, mime=mime, status=status)
    row = reader.read_record(blob, entry)
    assert row["at"] == "2026-12-14T13:44:00+00:00"
    assert row["cookie_names"] == ("session",)
    assert row["robots_tags"] == ("noindex", "bot: nofollow")
    assert row["headers"] == {"content-type": mime, "server": "demo"}
    saved = json.dumps(row)
    assert "secret" not in saved and "private challenge" not in saved
    replay = import_module("scripts.replay_static_pilot").SavedVisit([json.loads(saved)])
    response = await replay.get(entry["url"])
    assert response.body == body and response.status_code == status


@pytest.mark.parametrize(
    "field, value",
    [
        ("url", "https://example.com/"),
        ("timestamp", "20261214134401"),
        ("status", "429"),
        ("digest", "A" * 32),
        ("length", "1"),
        ("offset", "-5"),
        ("filename", "../x.warc.gz"),
        ("mime", "text/plain"),
        ("truncated", "length"),
    ],
)
def test_index_mismatch(reader: Any, field: str, value: str) -> None:
    blob, entry = capture()
    with pytest.raises(ValueError):
        reader.read_record(blob, {**entry, field: value})


@pytest.mark.parametrize(
    "url",
    [
        "http://example.org/",
        "https://alice:password@example.org/",
        "https://example.org/?key=private",
        "https://example.org/other",
        "https://127.0.0.1/",
        "https://example.org:444/",
        "https://example.org/#",
    ],
)
def test_even_a_matching_index_cannot_expand_scope(reader: Any, url: str) -> None:
    with pytest.raises(ValueError):
        reader.read_record(*capture(url=url))


@pytest.mark.parametrize(
    "before, after",
    [
        (b"hello", b"wrong"),
        (b"Server: demo", b"Server: fake"),
        (b"WARC-Type: response", b"WARC-Type: revisit"),
        (b"WARC-Date:", b"WARC-Truncated: length\r\nWARC-Date:"),
        (b"WARC-Date:", b"WARC-Segment-Number: 1\r\nWARC-Date:"),
        (b"WARC-Date:", b"WARC-Target-URI: https://other.org/\r\nWARC-Date:"),
        (b"WARC-Payload-Digest:", b"X-Ignored:"),
    ],
)
def test_incomplete_or_corrupt_record(reader: Any, before: bytes, after: bytes) -> None:
    blob, entry = capture()
    raw = gzip.decompress(blob)
    assert before in raw
    edited = gzip.compress(raw.replace(before, after))
    with pytest.raises(ValueError):
        reader.read_record(edited, {**entry, "length": str(len(edited))})


def test_only_one_bounded_member_and_one_record(reader: Any) -> None:
    blob, entry = capture()
    raw = gzip.decompress(blob)
    for bad in (
        blob[:-1],
        blob + blob,
        gzip.compress(raw + raw),
        gzip.compress(raw[:-1]),
        gzip.compress(b"A" * (reader.MAX_RANGE_BYTES + 1)),
    ):
        with pytest.raises(ValueError):
            reader.read_record(bad, {**entry, "length": str(len(bad))})


@pytest.mark.parametrize(
    "kwargs",
    [
        {"extra": ("Content-Encoding", "gzip")},
        {"extra": ("Content-Length", "1")},
        {"extra": ("Transfer-Encoding", "chunked")},
        {"extra": ("Content-Range", "bytes 0-1/9")},
        {"mime": "image/png"},
        {"status": 206},
        {"status": 304},
    ],
)
def test_reject_partial_or_unsupported_http(reader: Any, kwargs: dict[str, Any]) -> None:
    with pytest.raises(ValueError):
        reader.read_record(*capture(**kwargs))
