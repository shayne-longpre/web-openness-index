"""Paired browser comparison on one response; never give Chromium an open network."""

import json
from collections import Counter
from urllib.parse import urlsplit

from web_openness.domains import registrable_domain
from web_openness.probes import RobotsProbe
from web_openness.probes.base import ProbeContext
from web_openness.probes.provider_signals import challenge_actions
from web_openness.probes.robots import policy_allows

if __package__:
    from . import pilot_followup as follow
    from . import pilot_reference as reference
    from .paired_browser import PRIORITY_POLICIES, _asset_plan, declared_assets
else:
    import pilot_followup as follow
    import pilot_reference as reference
    from paired_browser import PRIORITY_POLICIES, _asset_plan, declared_assets

PRIORITY = reference.pilot_sources.OUT / "reference-priority.json"


def _confirm(page, control, reader, inspection):
    """Keep only evidence shared by the collector and Chrome's isolated DOM parser."""
    if (
        not inspection
        or inspection.get("settled") is not True
        or reader.get("same_text") is not True
    ):
        return
    if any(
        arm.get("error")
        or arm.get("comparison_stopped")
        or arm.get("outcome") != "html"
        or arm.get("settled") is not True
        or arm.get("sha256") != page.evidence.content_sha256
        or arm.get("at") != page.evidence.started_at.isoformat()
        for arm in (control, reader)
    ) or control.get("served_assets") != reader.get("served_assets"):
        return
    region, prose = inspection.get("region"), inspection.get("prose")
    if (
        inspection.get("paragraphs_laid_out") is True
        and region in ("article", "main")
        and prose in ("changed", "unchanged")
        and all(
            (arm.get("browser_region"), arm.get("browser_prose")) == (region, prose)
            for arm in (control, reader)
        )
    ):
        reader["paragraphs_laid_out"] = True
    if (
        inspection.get("controls_checked") is True
        and (inspection.get("login") or {}).get("credential") is True
        and all(
            arm.get("visible", {}).get("login") is True for arm in (control, reader, inspection)
        )
    ):
        reader["controls_checked"] = True


async def compare(page, ctx, browser, client, available, statuses, *, desktop=None):
    """Two isolated contexts. Share response bytes, not cookies or browser state."""
    budget = 6 if desktop else 12
    policy = getattr(browser, "asset_policy", "fifo")
    critical = policy in PRIORITY_POLICIES
    if policy != getattr(desktop, "asset_policy", "fifo"):
        raise ValueError("two observers must use the same asset policy")
    manifest = getattr(browser, "external_assets", None)
    if policy == "reviewed" and (
        manifest is None or manifest != getattr(desktop, "external_assets", None)
    ):
        raise ValueError("two observers must use the same reviewed manifest")
    if policy == "reviewed" and (
        client.config.max_redirects or client.config.transient_retry_limit
    ):
        raise ValueError("reviewed requests cannot redirect or retry")
    if critical:
        declared, priority = _asset_plan(
            page, expanded_assets=True, policy=policy, external_assets=manifest
        )
    else:
        declared, priority = declared_assets(page, expanded_assets=True), ()
    approved = manifest.for_page(ctx.page_url) if policy == "reviewed" else {}
    if policy == "reviewed" and not approved:
        raise ValueError("no review for this exact page origin")
    external = declared.keys() & approved.keys()
    reserved = set(priority)
    # Only one additional origin can be consulted. A priority entry there needs two
    # dispatches: one for that origin's policy, then one for the file.
    auxiliary_host = next(
        (urlsplit(u).hostname for u in priority if urlsplit(u).hostname != ctx.domain), None
    )
    if auxiliary_host:
        reserved.add(f"https://{auxiliary_host}/robots.txt")
        reserved = {u for u in reserved if urlsplit(u).hostname in {ctx.domain, auxiliary_host}}
    cache = {ctx.page_url: (None, page)}
    replayed = set()
    policies = {ctx.domain: ctx}
    stopped = False
    pending = None
    replay = False

    def permit(url):
        if stopped or url != pending or not available():
            return False
        host = urlsplit(url).hostname
        if not follow._available(ctx.domain, host):
            return False
        if host not in policies:
            return url == f"https://{host}/robots.txt"
        return policy_allows(policies[host], url)

    async def get(url, *, asset_origin=None):
        nonlocal pending, stopped
        pending = url
        if not permit(url) or len(statuses) >= budget:
            # The bridge never retries a denied file. Keep the slot available
            # for another permitted request instead of holding it forever.
            reserved.discard(url)
            return None
        # Policy lookups also spend a network slot, unlike a browser cache hit.
        if budget - len(statuses) <= len(reserved) and url not in reserved:
            return None
        reserved.discard(url)
        # Reserve before transport: cancelling a pending fetch must not free its
        # slot or allow another arm to continue without knowing the response.
        slot = len(statuses)
        statuses.append(None)
        try:
            response = await client.get(url, asset_origin=asset_origin)
        except BaseException:
            stopped = True
            raise
        statuses[slot] = response.status_code
        stopped = (
            response.status_code in {None, 401, 403, 429, 451, 503}
            or challenge_actions(response) != []
        )
        return response

    async def fetch(url, *, asset_origin=None):
        host = urlsplit(url).hostname
        if asset_origin is not None and (host == ctx.domain or asset_origin != ctx.origin):
            return None
        if url in cache:
            previous_origin, result = cache[url]
            if replay and previous_origin == asset_origin and result is not None:
                replayed.add(url)
            return result if previous_origin == asset_origin else None
        if replay:
            return None
        cache[url] = (asset_origin, None)
        # Non-declared requests are limited to literal imports from a stylesheet
        # verified by the bridge; imports never introduce a new origin.
        if url not in declared and not urlsplit(url).path.endswith(".css"):
            return None
        # Check every URL, not just the first file to open a new origin.
        if (
            host != ctx.domain
            and url not in external
            and registrable_domain(host) != registrable_domain(ctx.domain)
        ):
            return None
        if host not in policies:
            # One declared additional origin at most. A policy request spends one
            # of the shared slots; a denial never falls back to home rules.
            if (
                len(policies) > 1
                or url not in declared
                or (auxiliary_host and host != auxiliary_host)
            ):
                return None
            origin = f"https://{host}"
            response = await get(origin + "/robots.txt")
            if response is None:
                reserved.discard(url)
                return None
            other = ProbeContext(host, origin, client.config, client)
            policies[host] = other
            await RobotsProbe().interpret(other, response)
        # Never tell an outside library server which publisher we are visiting.
        result = await get(url, asset_origin=None if url in external else asset_origin)
        cache[url] = (asset_origin, result)
        return result

    client.request_allowed = permit
    control = await browser.observe(page, fetch, max_assets=6, expanded_assets=critical)
    control.pop("inspection", None)
    original_hash = control.pop("text_sha256", None)
    if stopped or not available() or control.get("error"):
        control["comparison_stopped"] = True
        return control, None
    # In the matched arm, Chrome can only consume responses the first observer
    # already obtained. It may request a different subset, not a second budget.
    replay = critical
    options = {}
    if replay and isinstance(desktop, reference.paired.PairedBrowser):
        # The corroboration module also imports the offline comparison benchmark.
        if __package__:
            from .pilot_corroboration import inspect
        else:
            from pilot_corroboration import inspect
        options["inspect"] = inspect
    improved = await (desktop or browser).observe(
        page, fetch, max_assets=6 if critical else 12, expanded_assets=True, **options
    )
    inspection = improved.pop("inspection", None)
    reader_hash = improved.pop("text_sha256", None)
    if desktop and reader_hash and original_hash:
        improved["same_text"] = reader_hash == original_hash
    if stopped:
        improved["comparison_stopped"] = True
    if options and replayed == {url for url, (_, result) in cache.items() if result is not None}:
        _confirm(page, control, improved, inspection)
    return improved, control


async def reader_view(desktop, page):
    """Inspect the exact selected work. Do not issue a second request for it or its assets."""

    async def cached(url):
        return page if url == page.requested_url else None

    view = await desktop.observe(page, cached, max_assets=0)
    view.pop("text_sha256", None)
    return view


async def benchmark():
    """Compare request order on the same verified cache. A miss still costs a slot."""
    counts = Counter(paired=0, comparable=0, equal_text=0)
    browser = reference.paired.PairedBrowser
    async with (
        browser(timeout=15, compare_text=True) as fifo,
        browser(timeout=15, compare_text=True, asset_policy="critical") as critical,
    ):
        async for kind, page, assets in reference.verified_cases():
            if kind != "landing":
                continue
            counts["attempted"] += 1

            async def cached(url, *, page=page, assets=assets, asset_origin=None):
                return page if url == page.requested_url else assets.get(url)

            original = await fifo.observe(page, cached, max_assets=6)
            proposed = await critical.observe(page, cached, max_assets=6)
            if original.get("error") or proposed.get("error"):
                continue
            counts["paired"] += 1
            if original["visible_text_chars"] or proposed["visible_text_chars"]:
                counts["comparable"] += 1
                counts["equal_text"] += original["text_sha256"] == proposed["text_sha256"]
            counts["equal_gates"] += original["visible"] == proposed["visible"]
            both = all(x["webmcp"]["supported"] for x in (original, proposed))
            counts["supported"] += both
            for key, row in (("fifo", original), ("critical", proposed)):
                counts[key + "_slots"] += row["asset_requests"]
                counts[key + "_served"] += row["served_assets"]
                counts[key + "_registered"] += both and bool(row["webmcp"]["registered"])
                counts[key + "_complete"] += row["complete"]
        return _validate(
            dict(
                version=1,
                cohort_sha256=reference.COHORT,
                chromium=fifo.browser.version,
                counts=counts,
            )
        )


def _validate(data):
    c = data["counts"]
    if (
        data["version"] != 1
        or data["cohort_sha256"] != reference.COHORT
        or any(type(v) is not int or v < 0 for v in c.values())
        or c["attempted"] != 20
        or not 0 < c["paired"] <= c["attempted"]
        or not c["equal_text"] <= c["comparable"] <= c["paired"]
        or max(c["equal_gates"], c["supported"]) > c["paired"]
        or any(
            c[k + "_registered"] > c["supported"]
            or c[k + "_complete"] > c["paired"]
            or not c[k + "_served"] <= c[k + "_slots"] <= 6 * c["paired"]
            for k in ("fifo", "critical")
        )
    ):
        raise ValueError("invalid asset comparison")
    return data


def load_priority():
    return _validate(json.loads(PRIORITY.read_bytes())) if PRIORITY.is_file() else None


def markdown(data):
    if not data:
        return ""
    c = _validate(data)["counts"]
    return (
        f"**File priority, offline.** {c['paired']} of {c['attempted']} saved landings yielded "
        f"both views. Reserving slots for a pinned tool adapter or a publisher-marked script "
        f"changed tool detection from {c['fifo_registered']} to {c['critical_registered']} of "
        f"{c['supported']} supported pairs. One integration accounts for the adapter sample. "
        f"Slots used: {c['fifo_slots']} → {c['critical_slots']} (six per page maximum). "
        f"Text matched on {c['equal_text']}/{c['comparable']} nonblank pairs and notice types "
        f"on {c['equal_gates']}/{c['paired']}. "
        f"Complete renders: {c['fifo_complete']} → {c['critical_complete']}. No live requests."
    )
