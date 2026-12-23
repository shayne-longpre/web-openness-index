"""Historical CCBot observations. Never dispatch, replay scripts or join to a live visit."""

from collections import Counter
from datetime import datetime

from web_openness.domains import canonical_hostname
from web_openness.probes import RobotsProbe
from web_openness.probes.base import ProbeContext, evidence_from_fetch
from web_openness.probes.provider_signals import challenge_actions
from web_openness.probes.static_access import StaticAccessProbe

if __package__:
    from . import pilot_matrix as matrix
else:
    import pilot_matrix as matrix

REUSE = "crawler.reuse_declarations"


def _context(host, row, path):
    origin = "https://" + host
    if row["url"] != origin + path or datetime.fromisoformat(row["at"]).tzinfo is None:
        raise ValueError("archive receipt has a different address or lacks a timezone")
    return ProbeContext(host, origin, matrix.crux_pilot.CONFIG, matrix.SavedVisit([row]))


async def _rules(host, row):
    ctx = _context(host, row, "/robots.txt")
    observations = await RobotsProbe().collect(ctx)
    if "robots_policy" not in ctx.shared:
        return {}
    cells = {}
    matrix.record(cells, observations)
    # User-agent lines can include arbitrary prose and contact URLs. Retain counts,
    # not raw tokens. The fixed purpose panel still identifies the ten test bots.
    paths = cells["crawler.declared_path_policies"]["value"]
    tokens = paths.pop("tokens")
    paths.update(declared=len(tokens), denied=sum(not allowed for allowed in tokens.values()))
    delays = cells["crawler.crawl_delays"]
    delays["value"] = dict(Counter((delays.get("value") or {}).values()))
    cells[REUSE] = matrix.from_probe((await StaticAccessProbe().collect(ctx))[REUSE])
    return cells


async def _page(host, row):
    # A WARC capture does not establish contemporaneous robots permission. Read
    # its verified bytes independently, without inventing policy or issuing a GET.
    ctx = _context(host, row, "/")
    page = await ctx.client.get(ctx.page_url)
    ctx.shared.update(
        homepage_response=page,
        homepage_evidence=evidence_from_fetch(page),
        homepage_challenged=challenge_actions(page) != [],
    )
    if matrix.disposition(page) == "html":
        ctx.shared["homepage_html"] = page.text
    result = {"cells": {}}
    await matrix.score_page(ctx, result)
    cells = result["cells"]
    for key in matrix.GROUPS["Request and delivery"]:
        # CCBot's response is not our request. The archive may omit headers.
        if not key.startswith("infrastructure.") or cells.get(key, {}).get("status") != "observed":
            cells.pop(key, None)
    if result["outcome"] != "html" and cells.get(REUSE, {}).get("status") != "observed":
        cells.pop(REUSE, None)
    return cells


async def assess(host: str, rules: dict | None, page: dict | None) -> dict:
    """Report only supported findings, with a separate timestamp for each capture."""
    if host != canonical_hostname(host):
        raise ValueError("expected a canonical Chrome sample hostname")
    captures = {
        "rules": await _rules(host, rules) if rules is not None else {},
        "page": await _page(host, page) if page is not None else {},
    }
    cells = {
        key: {**value, "source": source}
        for source, findings in captures.items()
        for key, value in findings.items()
        if key != REUSE and value["status"] in matrix.MEASURED | {"partial"}
    }
    reuse = {s: c[REUSE] for s, c in captures.items() if REUSE in c}
    hints = {s: c["value"] for s, c in reuse.items() if c["status"] == "observed"}
    if hints:
        cells[REUSE] = matrix.cell("observed", hints)
    elif len(reuse) == 2 and all(c["status"] == "no_evidence" for c in reuse.values()):
        cells[REUSE] = matrix.cell("no_evidence")
    return {
        "host": host,
        "rules_at": rules["at"] if rules else None,
        "page_at": page["at"] if page else None,
        "rules_status": rules["status"] if rules else None,
        "page_status": page["status"] if page else None,
        "cells": cells,
    }
