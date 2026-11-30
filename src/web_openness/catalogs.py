"""Explicit, bounded reference-data refreshes. Never called by the website scanner."""

import csv
import hashlib
import io
import json
import re
import time
from datetime import UTC, datetime
from typing import Any

import httpx
from pydantic import BaseModel, ConfigDict, Field

from web_openness.config import DEFAULT_USER_AGENT
from web_openness.domains import canonical_hostname

RADAR_URL = "https://api.cloudflare.com/client/v4/radar"
TRANCO_URL = "https://tranco-list.eu"


class RadarBot(BaseModel):
    # Preserve upstream categories, including future ones; do not reduce them to AI/not-AI.
    model_config = ConfigDict(populate_by_name=True)
    slug: str
    name: str
    operator: str | None
    categories: list[str]
    user_agent_patterns: list[str] = Field(alias="userAgentPatterns")


class BotDirectory(BaseModel):
    retrieved_at: str
    source_url: str
    response_sha256: list[str]
    bots: list[RadarBot]

    def token_index(self) -> dict[str, RadarBot]:
        """Only literal product-token candidates; never interpret UA regexes as robots names.

        Conflicting identities stay unmapped. An exact token lookup is a directory
        annotation, not verification that a request came from that operator.
        """
        index: dict[str, RadarBot] = {}
        ambiguous: set[str] = set()
        for bot in self.bots:
            for pattern in bot.user_agent_patterns:
                if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_.-]*", pattern):
                    continue
                token = pattern.lower()
                if token in index and index[token].slug != bot.slug:
                    ambiguous.add(token)
                index[token] = bot
        return {token: index[token] for token in sorted(index) if token not in ambiguous}


class ReferenceClient:
    """One request at a time, >=2 seconds apart, no retries or redirects.

    Authentication is attached only to the fixed Cloudflare origin. Failures stop
    the refresh; a partial directory is never passed off as a complete snapshot.
    """

    def __init__(self, client: httpx.Client, token: str = "", *, delay: float = 2.0) -> None:
        self.client = client
        self.token = token
        self.delay = max(2.0, delay)
        self.last_request: float | None = None
        self.requests = 0

    def _read(self, url: str, *, limit: int = 2_000_000) -> bytes:
        if self.last_request is not None:
            time.sleep(max(0, self.delay - (time.monotonic() - self.last_request)))
        headers = {"User-Agent": DEFAULT_USER_AGENT}
        if url.startswith(RADAR_URL + "/"):
            if not self.token:
                raise ValueError("CLOUDFLARE_API_TOKEN is required for Radar")
            headers["Authorization"] = f"Bearer {self.token}"
        elif not url.startswith(TRANCO_URL + "/"):
            raise ValueError("reference URL is outside the supported origins")
        self.last_request = time.monotonic()
        self.requests += 1
        with self.client.stream(
            "GET", url, headers=headers, follow_redirects=False, timeout=30
        ) as response:
            response.raise_for_status()
            body = bytearray()
            for chunk in response.iter_bytes():
                body.extend(chunk)
                if len(body) > limit:
                    raise ValueError("reference response exceeds its byte limit")
        return bytes(body)

    def _radar(self, path: str) -> tuple[dict[str, Any], str]:
        body = self._read(RADAR_URL + path)
        payload = json.loads(body)
        if (
            not isinstance(payload, dict)
            or payload.get("success") is not True
            or not isinstance(payload.get("result"), dict)
        ):
            raise ValueError("Cloudflare did not return a successful result")
        return payload["result"], hashlib.sha256(body).hexdigest()

    def bots(self, *, page_size: int = 500, max_pages: int = 10) -> BotDirectory:
        if not 1 <= page_size <= 1000 or not 1 <= max_pages <= 20:
            raise ValueError("invalid bot pagination bounds")
        bots: list[RadarBot] = []
        hashes = []
        seen: set[str] = set()
        for page in range(max_pages):
            result, digest = self._radar(f"/bots?limit={page_size}&offset={page * page_size}")
            rows = result.get("bots")
            if not isinstance(rows, list) or len(rows) > page_size:
                raise ValueError("unexpected bot-directory page")
            parsed = [RadarBot.model_validate(row) for row in rows]
            for bot in parsed:
                if not bot.slug or bot.slug in seen:
                    raise ValueError("duplicate bot identity; pagination may have drifted")
                seen.add(bot.slug)
            bots.extend(parsed)
            hashes.append(digest)
            if len(rows) < page_size:
                if not bots:
                    raise ValueError("empty directory; keep the previous snapshot")
                return BotDirectory(
                    retrieved_at=datetime.now(UTC).isoformat(),
                    source_url=RADAR_URL + "/bots",
                    response_sha256=hashes,
                    bots=sorted(bots, key=lambda bot: bot.slug),
                )
        raise ValueError("bot page budget exhausted; no complete snapshot produced")

    def domain(self, domain: str) -> dict[str, Any]:
        domain = canonical_hostname(domain)
        result, digest = self._radar(f"/ranking/domain/{domain}")
        details = result.get("details_0")
        if not isinstance(details, dict) or not isinstance(details.get("categories"), list):
            raise ValueError("unexpected Radar domain-category response")
        if any(
            not isinstance(item, dict)
            or not isinstance(item.get("name"), str)
            or type(item.get("id")) is not int
            for item in details["categories"]
        ):
            raise ValueError("unexpected Radar category shape")
        rank = details.get("rank")
        if rank is not None and (type(rank) is not int or rank < 1):
            raise ValueError("Radar rank must be a positive integer or absent")
        if details.get("bucket") is not None and not isinstance(details["bucket"], str):
            raise ValueError("Radar bucket must remain a string, not an exact rank")
        # Keep rank and bucket distinct, and retain the API's date range and category IDs.
        return {"domain": domain, "response_sha256": digest, "result": result}

    def tranco(self, list_id: str, *, limit: int) -> dict[str, Any]:
        if not re.fullmatch(r"[A-Z0-9]{4,10}", list_id) or not 1 <= limit <= 1_000_000:
            raise ValueError("use a fixed Tranco list ID and a limit from 1 to 1000000")
        metadata_body = self._read(f"{TRANCO_URL}/api/lists/id/{list_id}")
        metadata = json.loads(metadata_body)
        if (
            not isinstance(metadata, dict)
            or metadata.get("list_id") != list_id
            or metadata.get("available") is not True
        ):
            raise ValueError("requested Tranco list is not available")
        # Use the metadata's pinned download, but never follow it outside Tranco.
        url = metadata.get("download")
        if not isinstance(url, str) or not re.fullmatch(
            rf"https://tranco-list\.eu/download/{list_id}/(?:full|[0-9]+)", url
        ):
            raise ValueError("unexpected Tranco download URL")
        body = self._read(url, limit=40_000_000)
        exclusions: list[dict[str, Any]] = []
        rows = parse_tranco(body, limit=limit, exclusions=exclusions)
        return {
            "list_id": list_id,
            "retrieved_at": datetime.now(UTC).isoformat(),
            "metadata": metadata,
            "metadata_sha256": hashlib.sha256(metadata_body).hexdigest(),
            "download_sha256": hashlib.sha256(body).hexdigest(),
            "rows": rows,
            "excluded_placeholders": exclusions,
        }


def parse_tranco(
    body: bytes, *, limit: int, exclusions: list[dict[str, Any]] | None = None
) -> list[dict[str, Any]]:
    if limit < 1:
        raise ValueError("Tranco limit must be positive")
    rows = []
    seen: set[str] = set()
    for expected_rank, row in enumerate(csv.reader(io.StringIO(body.decode("utf-8"))), 1):
        if len(row) != 2 or row[0] != str(expected_rank):
            raise ValueError("Tranco ranks must be consecutive positive integers")
        if row[1].startswith("_wildcard_."):
            canonical_hostname(row[1].removeprefix("_wildcard_."))
            if exclusions is not None:
                exclusions.append({"rank": expected_rank, "placeholder": row[1]})
            continue
        domain = canonical_hostname(row[1])
        if domain != row[1] or domain in seen:
            raise ValueError("Tranco domains must be canonical and unique")
        seen.add(domain)
        rows.append({"rank": expected_rank, "domain": domain})
        if len(rows) == limit:
            return rows
    raise ValueError("Tranco download has fewer rows than requested")
