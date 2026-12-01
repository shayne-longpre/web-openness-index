"""Test a work declaration on pinned original HTML from stdin, entirely offline."""

import argparse
import asyncio
import hashlib
import json
import sys
from pathlib import Path
from urllib.parse import urlsplit

import httpx

from web_openness.config import ScanConfig
from web_openness.pipeline import Scanner
from web_openness.probes import HomepageProbe, PageSignalsProbe, RobotsProbe
from web_openness.validation import collector_fingerprint

LIMIT = 500_000


async def measure(body: bytes, *, url: str, sha256: str, expected: bool) -> dict:
    if not body or len(body) > LIMIT or hashlib.sha256(body).hexdigest() != sha256:
        raise ValueError("incorrect or incomplete archive input")
    robots = urlsplit(url)._replace(path="/robots.txt", query="", fragment="").geturl()
    visits: list[str] = []

    def respond(request: httpx.Request) -> httpx.Response:
        visits.append(str(request.url))
        if visits == [robots]:
            return httpx.Response(200, text="User-agent: *\nAllow: /")
        if visits == [robots, url]:
            return httpx.Response(200, headers={"content-type": "text/html"}, content=body)
        raise ValueError("unexpected replay URL")

    config = ScanConfig(
        page_mode=True,
        request_budget=2,
        request_delay_seconds=0,
        max_response_bytes=LIMIT,
        transient_retry_limit=0,
        politeness_db_path=None,
    )
    snapshot = await Scanner(
        config,
        probes=(RobotsProbe(), HomepageProbe(), PageSignalsProbe()),
        transport=httpx.MockTransport(respond),
    ).scan(url)
    if visits != [robots, url] or snapshot.errors:
        raise ValueError("incomplete scanner replay")
    obs = snapshot.observations["economic.subscription_required"]
    return {
        "mode": "original_html_archive_replay",
        "publisher_requests": 0,
        "code_sha256": collector_fingerprint(),
        "sha256": sha256,
        "url": url,
        "outcome": obs.outcome.value,
        "value": obs.value,
        "expected": expected,
        "matched": obs.outcome.value == "observed" and obs.value is expected,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    label = json.loads(args.manifest.read_bytes())
    result = asyncio.run(
        measure(
            sys.stdin.buffer.read(LIMIT + 1), **{k: label[k] for k in ("url", "sha256", "expected")}
        )
    )
    with args.output.open("x") as out:
        out.write(json.dumps({**result, "source": label["source"]}, indent=2) + "\n")
    print(result["outcome"], result["value"], "match:", result["matched"])
