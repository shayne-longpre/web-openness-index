"""Re-evaluate gaps on the original, hash-verified landing or linked page only."""

from collections import Counter
from urllib.parse import urlsplit

from web_openness.probes.base import ProbeContext, evidence_from_fetch

if __package__:
    from . import pilot_matrix as matrix
    from . import pilot_sources as sources
else:
    import pilot_matrix as matrix
    import pilot_sources as sources

FIELDS = ("legal.license", "economic.subscription_required")
PREVIOUS_GAP = "primary-work declarations are incomplete or ambiguous"
ARTICLE = "human.article_evidence"
DISCOVERY = {
    "agent.access_declarations",
    "agent.webmcp_forms",
    "agent.webmcp_reference",
    "agent.tool_submission",
    "agent.mcp",
    "agent.agent_card",
    "agent.interface_links",
    "agent.openapi",
    "agent.api_operations",
}
SOURCE = "human.source_text"
REPLAYABLE = DISCOVERY | set(FIELDS) | {SOURCE}
ABSENT = {
    "agent.api_operations": "no_advertised_description",
    "agent.tool_submission": "no_declared_form",
}


def eligible(cells):
    work = {k for k in FIELDS if cells.get(k) == matrix.cell("unknown", reason=PREVIOUS_GAP)}
    agent = {k for k in DISCOVERY if cells.get(k, {}).get("status") == "unknown"}
    if cells.get(SOURCE) == matrix.cell("unknown", reason="ambiguous_text"):
        return work | agent | {SOURCE}
    return work | agent


def confirmed(key, outcome):
    if key == SOURCE:
        return outcome == matrix.cell("observed", "static_text")
    return outcome["status"] in matrix.MEASURED or (
        key in ABSENT and outcome == matrix.cell("not_applicable", reason=ABSENT[key])
    )


async def _recheck(ctx, gaps):
    cells = {}
    if gaps - {SOURCE}:
        await matrix.record_declarations(ctx, cells)
    if SOURCE in gaps:
        cells[SOURCE] = matrix.cell(
            "observed", matrix.source_quality(ctx.shared["homepage_response"])
        )
    return {k: cells[k] for k in gaps if k in cells and confirmed(k, cells[k])}


def verified_article(row):
    """Apply only an article recovery or a product correction for this exact saved work."""
    visit, replay = row["project"], row["article_replay"]
    old, new = visit["cells"][ARTICLE], replay["cell"]
    value = new.get("value") or {}
    recovered = (
        old["status"] == "unknown"
        and new["status"] == "observed"
        and value.get("prose") in {"short", "substantial", "none"}
        and "non_article" not in value
    )
    withdrawn = (
        old["status"] == "observed"
        and new["status"] == "unknown"
        and new.get("reason") == "product_not_article"
        and value.get("non_article") == "product"
        and value.get("prose") == "unknown"
        and value.get("paragraphs") is None
        and value.get("characters") is None
    )
    if (
        row.get("followup")
        or not (work := visit.get("work"))
        or work["page_outcome"] != "html"
        or any(replay[k] != work[k] for k in ("host", "at", "html_sha256"))
        or not replay["html_sha256"]
        or work["host"] != visit["host"]
        or old.get("source") != "work"
        or new.get("source") != "work"
        or not (recovered or withdrawn)
    ):
        raise ValueError("mismatched article replay")
    return new


async def articles(rows):
    """Recheck the originally selected work, never a substitute. Count recoveries only."""
    results = matrix.pilot_followup.load_results()
    recovered = 0
    for row in rows:
        m = row["project"]
        work = m.get("work", {})
        old = m["cells"][ARTICLE]
        if (
            row.get("followup")
            or work.get("page_outcome") != "html"
            or old.get("source") != "work"
            or old["status"] not in {"unknown", "observed"}
        ):
            continue
        receipt = results[row["sample"]]["work"]
        if (
            work["host"] != m["host"]
            or work["host"] != urlsplit(receipt["url"]).netloc
            or work["at"] != receipt["at"]
            or work["html_sha256"] != receipt["sha256"]
            or not work["html_sha256"]
        ):
            raise ValueError("article replay does not match the work")
        page = await sources.saved_page(receipt)
        if not page:
            continue
        value = matrix.reader_access(
            page.text, page.requested_url, max_chars=matrix.crux_pilot.CONFIG.max_response_bytes
        )
        if old["status"] == "unknown" and value["prose"] != "unknown":
            cell = dict(status="observed", value=value, source="work")
        elif old["status"] == "observed" and value.get("non_article") == "product":
            cell = dict(status="unknown", value=value, source="work", reason="product_not_article")
        else:
            continue
        row["article_replay"] = dict(
            host=work["host"], at=work["at"], html_sha256=work["html_sha256"], cell=cell
        )
        seen = set(row["ever_measured"])
        if verified_article(row)["status"] == "observed":
            seen.add(ARTICLE)
            recovered += 1
        else:
            seen.discard(ARTICLE)
        row["ever_measured"] = sorted(seen)
    return recovered


async def rescore(rows, targets):
    """Keep old cells intact. Paired visits have no retained body to reinterpret."""
    prior = None
    changed = Counter()
    for row in rows:
        m = row["project"]
        if row.get("followup") or m["page_outcome"] != "html":
            continue
        gaps = eligible(m["cells"])
        if not gaps:
            continue
        host = row["sample"]
        target = targets[host]
        visit = sources.primary(target)
        if not visit and target["review_status"] == "prior_sample":
            if prior is None:
                prior = sources.prior_visits(targets.values())
            visit = prior.get(host)
        if not visit:
            continue
        receipt = visit["requests"][-1]
        if not (
            host == target["host"] == m["sample"]
            and visit["source"] == m["source"]
            and visit["host"] == m["host"]
            and receipt["url"].startswith("https://" + m["host"] + "/")
            and receipt["at"] == m["at"]
            and receipt["sha256"] == m["html_sha256"]
            and m["html_sha256"]
        ):
            raise ValueError("declaration replay does not match the page")
        page = await sources.saved_page(receipt)  # Also recomputes the digest of retained bytes.
        if page is None:
            continue
        ctx = ProbeContext(
            m["host"],
            "https://" + m["host"],
            matrix.crux_pilot.CONFIG,
            matrix.SavedVisit([]),
            target_url=page.requested_url,
            shared=dict(
                homepage_html=page.text,
                homepage_response=page,
                homepage_evidence=evidence_from_fetch(page),
            ),
        )
        resolved = await _recheck(ctx, gaps)
        if resolved:
            row["declaration_replay"] = dict(
                at=m["at"],
                host=m["host"],
                html_sha256=m["html_sha256"],
                cells=resolved,
            )
            answers = {k for k, value in resolved.items() if value["status"] in matrix.MEASURED}
            row["ever_measured"] = sorted(set(row["ever_measured"]) | answers)
            changed.update(resolved.keys())
    return changed
