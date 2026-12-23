"""Convert one Common Crawl CDX byte range to a private receipt. No network or rendering."""

import io
import re
import zlib
from datetime import datetime
from hashlib import sha256
from urllib.parse import urlsplit

import httpx

from web_openness.client import MAX_STORED_HEADER_CHARS, FetchResult, _extract_cookie_names
from web_openness.domains import canonical_hostname, registrable_domain
from web_openness.models import RequestRecord

if __package__:
    from .static_pilot import receipt
else:
    from static_pilot import receipt

MAX_BODY_BYTES = 4_000_000
MAX_RANGE_BYTES = 4_200_000
_FILE = re.compile(
    r"crawl-data/CC-MAIN-[0-9]{4}-[0-9]{2}/segments/[0-9]+(?:\.[0-9]+)?/"
    r"(?:warc|robotstxt|crawldiagnostics)/CC-MAIN-[\w.-]+\.warc\.gz"
)


def _inflate(blob: bytes) -> io.BytesIO:
    # Never let a gzip member determine its own memory budget. Require CRC and exact EOF.
    decoder = zlib.decompressobj(16 + zlib.MAX_WBITS)
    try:
        raw = decoder.decompress(blob, MAX_RANGE_BYTES + 1)
    except zlib.error:
        raise ValueError("invalid gzip member") from None
    if not decoder.eof or decoder.unused_data or len(raw) > MAX_RANGE_BYTES:
        raise ValueError("expected one complete, bounded gzip member")
    # Bound header parsing separately from document size.
    first = raw.find(b"\r\n\r\n", 0, 65_536)
    if first < 0 or raw.find(b"\r\n\r\n", first + 4, first + 131_072) < 0:
        raise ValueError("missing or oversized record headers")
    return io.BytesIO(raw)


def read_record(blob: bytes, entry: dict) -> dict:
    """Read a frozen HTTPS homepage or robots response. Raises ValueError on bad evidence.

    The caller checks membership in the frozen panel and the archive's Content-Range.
    The compressed bytes alone cannot establish which file or offset supplied them.
    """
    from warcio.exceptions import ArchiveLoadFailed
    from warcio.recordloader import ArcWarcRecordLoader
    from warcio.statusandheaders import StatusAndHeadersParserException

    url = str(entry.get("url", ""))
    parsed = urlsplit(url)
    host = canonical_hostname(parsed.hostname or "")
    registrable_domain(host)
    digest = str(entry.get("digest", "")).removeprefix("sha1:")
    if (
        url not in (f"https://{host}/", f"https://{host}/robots.txt")
        or not _FILE.fullmatch(str(entry.get("filename")))
        or not re.fullmatch(r"[0-9]{1,18}", str(entry.get("offset")))
        or not 0 < len(blob) <= MAX_RANGE_BYTES
        or str(entry.get("length")) != str(len(blob))
        or not re.fullmatch(r"[A-Z2-7]{32}", digest)
        or entry.get("truncated") not in (None, False, "", "-")
    ):
        raise ValueError("invalid CDX record")

    stream = _inflate(blob)
    try:
        record = ArcWarcRecordLoader().parse_record_stream(
            stream, known_format="warc", check_digests="raise"
        )
        body = record.raw_stream.read(MAX_BODY_BYTES + 1)
    except (
        ArchiveLoadFailed,
        StatusAndHeadersParserException,
        EOFError,
        AttributeError,
        ValueError,
    ):
        raise ValueError("malformed WARC or digest mismatch") from None

    warc = httpx.Headers(record.rec_headers.headers, encoding="utf-8")
    http = record.http_headers
    if (
        record.rec_type != "response"
        or not http
        or warc.get("warc-type") != "response"
        or warc.get("content-type", "").lower().replace(" ", "")
        != "application/http;msgtype=response"
        or warc.get("warc-target-uri") != url
        or warc.get("warc-payload-digest") != "sha1:" + digest
        or not record.digest_checker.passed
        or "warc-truncated" in warc
        or any(k.startswith("warc-segment-") for k in warc)
        or len(body) > MAX_BODY_BYTES
        or len(body) != record.payload_length
        or stream.read() != b"\r\n\r\n"
    ):
        raise ValueError("incomplete or mismatched WARC response")

    date = warc.get("warc-date", "")
    if not re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{1,6})?Z", date):
        raise ValueError("invalid WARC timestamp")
    at = datetime.fromisoformat(date)
    status = http.get_statuscode()
    headers = httpx.Headers(http.headers, encoding="utf-8")
    mime = headers.get("content-type", "").partition(";")[0].lower().strip()
    allowed = {"text/html", "application/xhtml+xml"}
    if parsed.path == "/robots.txt" or status != "200":
        allowed.add("text/plain")
    if (
        at.strftime("%Y%m%d%H%M%S") != str(entry.get("timestamp"))
        or status != str(entry.get("status"))
        or not re.fullmatch(r"[2-5][0-9]{2}", status)
        or status in {"206", "304"}
        or mime not in allowed
        or str(entry.get("mime", mime)).lower() != mime
        or "content-range" in headers
        or "transfer-encoding" in headers
        or headers.get("content-encoding", "identity").lower() != "identity"
        or headers.get("content-length", str(len(body))) != str(len(body))
    ):
        raise ValueError("unsupported or mismatched HTTP response")

    evidence = RequestRecord(
        requested_url=url,
        started_at=at,
        elapsed_ms=0,
        status_code=int(status),
        response_bytes=len(body),
        content_sha256=sha256(body).hexdigest() if body else None,
    )
    return receipt(
        FetchResult(
            url,
            url,
            int(status),
            http.protocol,
            {k: v[:MAX_STORED_HEADER_CHARS] for k, v in headers.items()},
            body,
            False,
            None,
            evidence,
            cookie_names=_extract_cookie_names(headers.get_list("set-cookie")),
            robots_tags=tuple(
                v[:MAX_STORED_HEADER_CHARS] for v in headers.get_list("x-robots-tag")[:32]
            ),
        )
    )
