"""One bounded visit: verify the receipt, observe the page, and score that visit alone."""

import asyncio
from dataclasses import replace

from web_openness.client import SiteClient
from web_openness.domains import registrable_domain
from web_openness.probes import RobotsProbe
from web_openness.probes.base import ProbeContext
from web_openness.probes.robots import policy_allows

if __package__:
    from . import crux_pilot as panel
    from . import pilot_external_assets as external
    from . import pilot_fidelity
    from . import pilot_followup as follow
    from . import pilot_matrix as matrix
    from . import pilot_sources as sources
else:
    import crux_pilot as panel
    import pilot_external_assets as external
    import pilot_fidelity
    import pilot_followup as follow
    import pilot_matrix as matrix
    import pilot_sources as sources

runner = panel.runner
UA = panel.CONFIG.user_agent + " ResearchBrowser/1.0"
CONFIG = replace(panel.CONFIG, request_budget=7)
NO_LIVE = {"xcity.jp"}  # Explicit individual instruction for the archived catalog.


async def observe(
    visit,
    result,
    pace,
    browser,
    *,
    transport_factory=runner.first_wave.WaveTransport,
    reuse=False,
    max_assets=3,
    study=None,
    desktop=None,
):
    """Either compare an independent GET or render the verified response in memory."""
    if result["end"] != "home" or 429 in result["status"]:
        return None
    host = visit["host"]
    rules, document = visit["requests"]
    root = registrable_domain(result["host"])
    if (
        host not in {root, "www." + root}
        or root in NO_LIVE
        or rules["url"] != f"https://{host}/robots.txt"
        or not document["url"].startswith(f"https://{host}/")
    ):
        raise ValueError("page outside paired origin")
    page = await sources.saved_page(document)
    if not page or matrix.is_interstitial(page.text) or matrix.notice(page, rules=False):
        return None
    ctx = ProbeContext(
        host, "https://" + host, CONFIG, matrix.SavedVisit([rules]), target_url=page.requested_url
    )
    await RobotsProbe().collect(ctx)
    if not policy_allows(ctx, ctx.page_url):
        return None
    transport = transport_factory(pace)
    delay = ctx.shared["robots_policy"].crawl_delay(CONFIG.user_agent_token) or 0
    trial = study is not None and study["trial"]
    if getattr(browser, "asset_policy", None) == "reviewed" and (
        not desktop or not study or not study.get("landing_only")
    ):
        raise ValueError("reviewed runs must be landing-only browser pairs")
    if desktop and (trial or not study or max_assets != 6):
        raise ValueError("desktop observations require a six-file expansion visit")
    if study is not None and not reuse:
        raise ValueError("comparison requires one verified document")
    config = replace(
        CONFIG,
        user_agent=UA,
        request_budget=13 if trial else 1 + max_assets,
        request_delay_seconds=max(CONFIG.request_delay_seconds, delay),
    )
    # Honor the previous navigation's spacing even when the transport changes.
    transport.next_host = asyncio.get_running_loop().time() + config.request_delay_seconds
    statuses = []
    started = False

    def allowed(url):
        return (
            not follow._paused()
            and not (pace.directory / "STOP").exists()
            and follow._available(result["host"], host)
            and policy_allows(ctx, url)
        )

    try:
        async with SiteClient(
            config, transport=transport, request_allowed=allowed, browser_policies=True
        ) as client:

            async def fetch(url):
                nonlocal started
                if not allowed(url) or (not started and url != page.requested_url):
                    return None
                if url == page.requested_url:
                    if started:
                        return None
                    started = True
                    if reuse:
                        return page
                response = await client.get(url)
                statuses.append(response.status_code)
                return response

            if trial or desktop:
                pair, control = await pilot_fidelity.compare(
                    page,
                    ctx,
                    browser,
                    client,
                    lambda: allowed(ctx.page_url),
                    statuses,
                    desktop=desktop,
                )
                if desktop and control is not None:
                    pair, reader = control, pair
                    pair["desktop"] = reader
                    if reader.get("comparison_stopped") or reader.get("error"):
                        pair["comparison_stopped"] = True
                elif control is not None:
                    pair["control"] = {
                        k: control.get(k)
                        for k in (
                            "complete",
                            "error",
                            "served_assets",
                            "prose",
                            "visible_text_chars",
                        )
                    }
                client.request_allowed = allowed
            else:
                pair = await browser.observe(page, fetch, max_assets=max_assets)
            if (
                study is not None
                and not study.get("landing_only")
                and not (
                    pair.get("comparison_stopped")
                    or pair.get("asset_stop_status")
                    or pair.get("error")
                    or any(s in {401, 403, 429, 451, 503} for s in statuses)
                )
            ):
                ctx.shared["homepage_response"] = page
                job = follow.candidates(ctx, version=study.get("selection_version", 2))
                if job["permitted"] and allowed(job["work"]):
                    work = await client.get(job["work"])
                    statuses.append(work.status_code)
                    study["work"] = runner.pilot.receipt(work)
                    study["end"] = "work"
                    if (
                        desktop
                        and matrix.disposition(work) == "html"
                        and not matrix.is_interstitial(work.text)
                        and not matrix.notice(work, rules=False)
                    ):
                        pair["desktop_work"] = await pilot_fidelity.reader_view(desktop, work)
            if reuse:
                pair["mode"] = "saved_chromium"
                pair.pop("same_body", None)
            return dict(pair, crawler_sha256=document["sha256"], crawler_at=document["at"])
    finally:
        result["dispatch"].extend(transport.dispatch)
        result["status"].extend(statuses)


async def score(t, visit, browser=None, *, study=None):
    """Use only the current visit. Never attach an earlier replay to a fresh page."""
    doc = visit["requests"][-1]
    if browser is not None and (
        not doc["sha256"]
        or browser.get("crawler_sha256") != doc["sha256"]
        or browser.get("crawler_at") != doc["at"]
    ):
        raise ValueError("browser visit does not match the crawler receipt")
    return await matrix.domain_row(
        {**t, "review_status": "v3" if study and study.get("selection_version") == 3 else "v2"},
        previous=visit,
        follow=study,
        browser=lambda url, html: browser if url == visit["requests"][-1]["url"] else None,
    )


async def collect_one(
    t,
    group,
    pace,
    browser,
    *,
    reuse=False,
    max_assets=3,
    trial=None,
    desktop=None,
    landing_only=False,
):
    policy = getattr(browser, "asset_policy", "fifo")
    enhanced = policy in pilot_fidelity.PRIORITY_POLICIES
    if enhanced and (
        not reuse
        or trial is not False
        or max_assets != 6
        or getattr(desktop, "asset_policy", None) != policy
    ):
        raise ValueError("enhanced visits require a six-file pair outside the original trial")
    host = t["host"]
    if policy == "reviewed":
        manifest = getattr(browser, "external_assets", None)
        if (
            not isinstance(manifest, external.ExternalAssets)
            or manifest != getattr(desktop, "external_assets", None)
            or t["url"] != f"https://{host}/"
            or not manifest.for_page(t["url"])
        ):
            raise ValueError("both observers need the same review for this exact landing")
        landing_only = True
    captures = []
    result = await runner.recover(
        host,
        "paired",
        pace,
        entry=t["url"],
        captures=captures,
        config=CONFIG,
        max_hops=0 if landing_only else 5,
        expanded_redirects=True,
    )
    result.update(entry=t["url"], group=group)
    if enhanced:
        result["reader_method"] = f"{policy}-v3"
    # Keep counts, origin changes and stop reasons, not arbitrary redirect paths or content.
    result["stops"] = [
        o["redirect_stop"] for o in result.pop("observations") if o.get("redirect_stop")
    ]
    if not captures or not captures[-1]["requests"]:
        return result
    last = captures[-1]
    visit = sources._visit(last, "paired")
    result["rules_hops"] = sum(len(v.get("rules_redirects", [])) for v in captures)
    result["origin_changes"] = len(captures) - 1
    # Only the validator's public, query-free destinations, never raw Location values.
    result["approved_redirects"] = [
        dict(at=r["at"], status=r["status"], destination=r["safe_redirect"])
        for v in captures
        for r in (*v.get("rules_redirects", ()), *v["requests"])
        if r.get("safe_redirect")
    ]
    result["failures"] = [
        {
            "request": "rules" if i == 0 else "page",
            "error": r["error"],
            "phase": r.get("failure_phase"),
        }
        for v in captures
        for i, r in enumerate(v["requests"])
        if r.get("error") and r["error"] != "TooManyRedirects"
    ]
    study = None if trial is None else dict(selection_version=3 if enhanced else 2, trial=trial)
    if study is not None and landing_only:
        study["landing_only"] = True
    result["pair"] = await observe(
        visit,
        result,
        pace,
        browser,
        reuse=reuse,
        max_assets=max_assets,
        study=study,
        desktop=desktop,
    )
    result["measurement"] = await score(t, visit, result["pair"], study=study)
    if trial:
        result["trial"] = True
    if enhanced:
        result["measurement"]["reader_method"] = result["reader_method"]
    elif desktop:
        result["reader_run"] = True
    return result
