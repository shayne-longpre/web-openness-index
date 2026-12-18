"""Private page shortlist; never schedules HTTP requests or follows a link."""

import json
import os
from pathlib import Path
from typing import Any

from web_openness.client import FetchResult
from web_openness.models import DomainSnapshot, Observation
from web_openness.page_selection import select_pages
from web_openness.probes.base import ProbeContext
from web_openness.probes.robots import policy_allows
from web_openness.site_profile import page_profile


def describe_page(
    context: ProbeContext, observations: dict[str, Observation], *, seed: str, limit: int
) -> dict[str, Any]:
    result = context.shared.get("homepage_response")
    html = context.shared.get("homepage_html")
    if not (
        isinstance(result, FetchResult)
        and result.status_code == 200
        and not result.error
        and not result.truncated
        and not context.shared.get("homepage_challenged")
        and isinstance(html, str)
        and result.final_url == context.page_url
    ):
        html = None
    row: dict[str, Any] = {"profile": page_profile(html, observations)}
    if context.page_url != context.origin + "/":
        return row
    selection = select_pages(
        context.page_url,
        html,
        seed=seed,
        limit=limit,
        robots_tags=result.robots_tags if isinstance(result, FetchResult) else (),
    )
    row.update(
        seed=seed,
        limit=limit,
        status=selection.status,
        tier=selection.tier,
        eligible=selection.eligible,
        probability=selection.probability,
        pages=[
            {"url": url, "allowed_at_selection": policy_allows(context, url)}
            for url in selection.urls
        ],
    )
    return row


def save_shortlist(directory: Path, snapshot: DomainSnapshot, context: ProbeContext) -> None:
    config = context.config
    details = describe_page(
        context, snapshot.observations, seed=config.study_seed, limit=config.study_pages
    )
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    with open(
        directory / f"{snapshot.run_id}.jsonl",
        "x",
        encoding="utf-8",
        opener=lambda path, flags: os.open(path, flags, 0o600),
    ) as output:
        row = {
            "host": snapshot.domain,
            "run_id": snapshot.run_id,
            "url": snapshot.target_url,
            **details,
        }
        output.write(json.dumps(row, sort_keys=True) + "\n")
