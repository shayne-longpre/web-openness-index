"""Replay the rules and the requested page from one capture. No external requests."""

import asyncio
import hashlib
import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any
from urllib.parse import urljoin

import httpx

from web_openness.config import ScanConfig
from web_openness.pipeline import Scanner
from web_openness.probes import (
    HomepageProbe,
    MetadataProbe,
    PageSignalsProbe,
    ResponseProbe,
    RobotsProbe,
)
from web_openness.probes.access_rules import PANEL
from web_openness.probes.robots import parse_robots

ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "validation/page-pairs.json"
# Companion works and controls for the machine-link sample. Keep the failed requests.
EXTRA = (
    "release-pair/disconnect-free",
    "access-contrast/africa-free",
    "access-contrast/africa-paid",
    "access-contrast/new-scientist-free",
    "access-declaration/new-scientist-paid",
    "access-holdout/tangle-friday",
    "access-holdout-pair/tangle-monday",
    "access-holdout-pair/aapc-meter",
    "access-holdout-pair/aapc-index",
    "access-declaration-transfer/evolve-declaration",
    "access-declaration-holdout/evolve-holdout",
    "2026-11-29-access/course-index",
    "2026-11-29-access/course-challenge",
    "2026-11-29-access-extra/fixture-429-go",
    "2026-11-28/http-auth",
    "2026-11-28/http-payment",
)


def selected() -> Iterator[str]:
    sources = json.loads((ROOT / "validation/inputs-machine-followup.json").read_text())
    yield from (f"{source['dir']}/{name}" for name, source in sources.items())
    yield from EXTRA


async def compare(source: str) -> dict[str, Any]:
    case = ROOT / "data/validation" / source
    manifest = json.loads((case.parent / "capture.json").read_text())
    rows = json.loads(case.with_name(case.name + "-inputs.json").read_text())
    # A capture can also contain sitemaps and API descriptions. Require one exact match.
    try:
        (url,) = (c["target"] for c in manifest["cases"] if c["id"] == case.name)
        (rules,) = (row for row in rows if row["requested_url"] == urljoin(url, "/robots.txt"))
        (page,) = (row for row in rows if row["requested_url"] == url)
    except ValueError as exc:
        raise ValueError(f"Missing or ambiguous capture for {source}") from exc
    responses = {}
    for row in (rules, page):
        body = row["text"].encode()
        digest = hashlib.sha256(body).hexdigest() if body else None
        if (
            row["error"]
            or row["truncated"]
            or digest != row["sha256"]
            or row["final_url"] != row["requested_url"]
        ):
            raise ValueError(f"Cannot verify {source}")
        headers = {
            k: v
            for k, v in row["headers"].items()
            if k not in {"content-length", "content-encoding"}
        }
        responses[row["requested_url"]] = httpx.Response(
            row["status"], headers=headers, content=body
        )

    def respond(request: httpx.Request) -> httpx.Response:
        return responses.pop(str(request.url))

    snapshot = await Scanner(
        ScanConfig(
            page_mode=True,
            request_budget=2,
            request_delay_seconds=0,
            transient_retry_limit=0,
            politeness_db_path=None,
        ),
        probes=(
            RobotsProbe(),
            HomepageProbe(),
            ResponseProbe(),
            PageSignalsProbe(),
            MetadataProbe(),
        ),
        transport=httpx.MockTransport(respond),
    ).scan(url)
    if snapshot.errors or responses or snapshot.request_count != 2:
        raise ValueError(f"Incomplete replay: {source}")
    obs = snapshot.observations
    groups = obs["crawler.purpose_policies"].value
    if not groups or rules["status"] not in (200, 404, 410):
        raise ValueError(f"Cannot compare rules for {source}")
    policy = parse_robots(rules["text"] if rules["status"] == 200 else "").policy
    root = urljoin(url, "/")
    names = [name for group in PANEL.values() for name in group]
    denied = [name for group in groups.values() for name in group["disallowed"]]
    root_denied = [name for name in names if not policy.can_fetch(root, name)]
    links = obs["agent.interface_links"]
    pay = obs["human.paywall_detected"]

    def count(key: str) -> int | None:
        item = obs[key]
        return len(set(item.value)) if item.outcome in ("observed", "no_evidence") else None

    return {
        "source": source,
        "url": url,
        "at": page["observed_at"],
        "sha256": page["sha256"],
        "rules_at": rules["observed_at"],
        "rules_sha256": rules["sha256"],
        "rules_status": rules["status"],
        "status": page["status"],
        "denied": denied,
        "root_denied": root_denied,
        "preferences": obs["crawler.content_signals"].value,
        "pay": pay.value["markers"] if pay.value else [] if pay.outcome == "no_evidence" else None,
        "login": obs["human.login_required"].value,
        "challenge": obs["infrastructure.challenge_response"].value,
        "subscription": obs["economic.subscription_required"].value,
        "feeds": count("metadata.feeds"),
        "mcp": count("agent.mcp"),
        "cards": count("agent.agent_card"),
        "links": len({link["url"] for link in links.value if link["same_site"]})
        if links.outcome in ("observed", "no_evidence")
        else None,
    }


async def panel() -> dict[str, Any]:
    return {
        "scope": "Selected rules and page from the same visit. Named exclusions are declared, "
        "not observed blocks. A missing marker does not establish free access. Link counts "
        "are unique destinations, not usable services. No enrollment, tool invocation or payment.",
        "live_requests": 0,
        "purposes": {k: list(v) for k, v in PANEL.items()},
        "pages": [await compare(source) for source in selected()],
    }


if __name__ == "__main__":
    print(json.dumps(asyncio.run(panel()), indent=2))
