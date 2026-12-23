"""The pilot's questions. Keys shared with the scanner keep its narrow definitions."""

if __package__:
    from . import pilot_browser_evidence as evidence
else:
    import pilot_browser_evidence as evidence

GROUPS = {
    "Readers": {
        "human.source_text": "Is there text outside scripts, or just an empty shell?",
        "human.paywall_detected": "Does the page show a payment clue?",
        "human.login_required": "Did we receive a sign-in requirement?",
        "economic.subscription_required": "Does the publisher explicitly require a subscription?",
        "human.article_evidence": "How much article prose arrived, with what notices?",
        "human.cookie_wall_detected": "Is there consent software in the page?",
        "human.rendered_gates": "Which sign-in, payment, consent or CAPTCHA elements appeared?",
        "crawler.browser_http_difference": "Did comparable paragraphs change when rendered?",
    },
    "Crawlers": {
        "crawler.purpose_policies": "Which bots are excluded, grouped by purpose?",
        "crawler.declared_path_policies": "What applies to named bots and everyone else?",
        "crawler.work_policy_delta": "Do rules change between the landing page and the work?",
        "crawler.bot_categories": "Which kinds of bots does the publisher name?",
        "crawler.page_directives": "Does the page restrict indexing, previews or AI use?",
        "crawler.crawl_delays": "Does the publisher request a slower crawl?",
        "crawler.sitemaps": "Does the publisher point crawlers to a site map?",
    },
    "Reuse": {
        "crawler.content_signals": "What does the rules file say about AI training and use?",
        "crawler.reuse_declarations": "Are there machine-readable license, reuse or price clues?",
        "legal.license": "Does this page explicitly link or declare a license?",
    },
    "Assistants and tools": {
        "agent.access_declarations": "Are guides, formats, skills or sign-in routes advertised?",
        "agent.webmcp_forms": "Are there forms explicitly described as tools for an assistant?",
        "agent.webmcp_runtime": "Did any tool register in our browser replay?",
        "agent.tool_capabilities": "Do tool names suggest reading, searching, asking or acting?",
        "agent.tool_submission": "Do tool forms request automatic submission?",
        "agent.webmcp_reference": "Does inline code reference the browser tool interface?",
        "agent.mcp": "Does this page link to a possible MCP resource?",
        "agent.agent_card": "Does it link to a description of an agent?",
        "agent.interface_links": "Are candidate interfaces on this site or elsewhere?",
        "agent.openapi": "Is there a verified, advertised API description?",
        "agent.api_operations": "Which methods and sign-in requirements does it declare?",
        "metadata.opensearch_url": "Is a machine-readable search description advertised?",
        "metadata.feeds": "Can software find a feed of updates?",
        "agent.tollbit_gateway": "Do public domain records suggest a TollBit gateway?",
    },
    "Request and delivery": {
        "human.http_access_disposition": "What response did our page request receive?",
        "infrastructure.challenge_response": "Did a header explicitly challenge our client?",
        "human.rate_limited": "Was the page request rate-limited?",
        "infrastructure.bot_management_hints": "Which bot-management services left cookie clues?",
        "infrastructure.cdn": "Which delivery networks left header clues?",
    },
}
KEYS = tuple(key for group in GROUPS.values() for key in group)
MEASURED = {"observed", "no_evidence"}


def cell(status, value=None, reason=None):
    result = {"status": status}
    if value is not None:
        result["value"] = value
    if reason:
        result["reason"] = reason
    return result


def finding(value, *, incomplete=False):
    if incomplete:
        return cell("partial" if value else "unknown", value or None, "incomplete_source")
    return cell("observed", value) if value else cell("no_evidence")


def from_probe(obs):
    """Retain a negative observation only for the exact cue the probe checked."""
    if obs.outcome == "error":
        return cell("unknown", reason=obs.method)
    if obs.outcome == "skipped":
        return cell("not_attempted", reason=obs.method)
    return cell(obs.outcome.value, obs.value)


def _tool_intents(static, render, tools):
    # A form can appear in both sources. Never add those two counts together.
    forms = evidence.capabilities(static["form_capabilities"], static["webmcp_forms"])
    registered = (tools or {}).get("capabilities")
    if forms or registered:
        return cell("observed", {"forms": forms, "registered": registered})
    if tools and not tools["registered"] and not static["html_incomplete"] and forms == {}:
        return cell("not_applicable", reason="no_observed_tools")
    if not render:
        return cell("not_attempted", reason="browser_pending")
    if evidence.unsupported(render):
        return cell("unknown", reason="unsupported_browser")
    return cell("unknown", reason="incomplete_tool_inventory")


def add_browser(cells, static, render):
    """Do not count a missing script or unavailable browser API as a negative."""
    forms = static["webmcp_forms"]
    partial = static["html_incomplete"]
    cells["agent.webmcp_forms"] = finding(forms, incomplete=partial)
    cells["agent.webmcp_reference"] = finding(static["webmcp_reference"], incomplete=partial)
    if forms:
        cells["agent.tool_submission"] = cell(
            "partial" if partial else "observed",
            {"automatic": static["webmcp_autosubmit"], "forms": forms},
        )
    elif partial:
        cells["agent.tool_submission"] = cell("unknown", reason="incomplete_source")
    else:
        cells["agent.tool_submission"] = cell("not_applicable", reason="no_declared_form")
    tools = evidence.runtime(render or {})
    cells[evidence.INTENTS] = _tool_intents(static, render, tools)
    if not render or render.get("error"):
        for key in (evidence.RUNTIME, evidence.GATES, evidence.PROSE):
            cells[key] = (
                cell("error", reason=render["error"])
                if render
                else cell("not_attempted", reason="browser_pending")
            )
        return
    if tools is None:
        reason = "unsupported_browser" if evidence.unsupported(render) else "incomplete_source"
        cells[evidence.RUNTIME] = cell("unknown", reason=reason)
    else:
        cells[evidence.RUNTIME] = finding(tools if tools["registered"] else None)
    full = evidence.complete(render)
    visible = evidence.markers(render)
    cells[evidence.GATES] = finding(visible, incomplete=not full or visible is None)
    comparison = evidence.paragraphs(render)
    cells[evidence.PROSE] = (
        cell("observed" if full else "partial", comparison)
        if comparison
        else cell("unknown", reason="no_comparable_paragraphs")
    )
