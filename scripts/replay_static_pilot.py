"""Offline only: replay the fixed sample, emitting no page text, links or header values."""

import asyncio
import base64
import gzip
import hashlib
import json
from urllib.parse import urlsplit

from web_openness.article_text import MAX_DOCUMENT_CHARS
from web_openness.client import FetchResult
from web_openness.models import RequestRecord
from web_openness.probes import (
    HomepageProbe,
    MetadataProbe,
    PageSignalsProbe,
    ResponseProbe,
    RobotsProbe,
)
from web_openness.probes.access_rules import PANEL, page_directives
from web_openness.probes.base import ProbeContext
from web_openness.probes.metadata import MetadataHTMLParser, _absolute_urls, _http_url
from web_openness.probes.provider_signals import challenge_actions
from web_openness.probes.static_access import StaticAccessProbe
from web_openness.reader_access import choose_work
from web_openness.redirects import recovery_url
from web_openness.static_html import parse_static_html
from web_openness.study_pages import describe_page

if __package__:
    from .static_pilot import CONFIG, FRAME, OUT, frame
else:
    from static_pilot import CONFIG, FRAME, OUT, frame

REPORT = FRAME.with_name("static-pilot-results.jsonl")


# Never expand the fixed ten-name denominator. These are literal, separately
# named controls, not predictions of how particular products honor rules.
SUPPLEMENT = {
    "archive": ("ccbot",),
    "search": ("duckassistbot", "amzn-searchbot"),
    "mixed": ("amazonbot", "applebot"),
    "requested": ("amzn-user",),
    "use_only": ("applebot-extended", "google-extended"),
}


def named_controls(robots, policy, url):
    names = set(robots["crawler.user_agents"].value)
    return {
        bot: "allow" if policy.can_fetch(url, bot) else "disallow"
        for group in SUPPLEMENT.values()
        for bot in group
        if bot in names
    }


class SavedVisit:
    """ProbeContext adapter: only exact recorded requests can be consumed."""

    def __init__(self, rows):
        self.rows = iter(rows)

    async def set_domain_delay(self, url, delay):
        pass  # Replay does not dispatch requests.

    async def get(self, url):
        row = next(self.rows)
        if row["url"] != url:
            raise ValueError("request differs from saved visit")
        final = row.get("final_url", url)
        if final != url and (
            not url.endswith("/robots.txt")
            or recovery_url(url, final, expanded=True) != final
            or urlsplit(final).netloc != urlsplit(url).netloc
        ):
            raise ValueError("unverified policy destination")
        headers = row["headers"].copy()
        body = (
            base64.b64decode(row["body_b64"], validate=True)
            if "body_b64" in row
            else row["text"].encode()
        )
        media = headers.get("content-type", "").partition(";")[0].strip().lower()
        retained = not row["error"] and (
            url.endswith("/robots.txt") or media in {"text/html", "application/xhtml+xml"}
        )
        digest = hashlib.sha256(body).hexdigest() if body else None
        if (retained and digest != row["sha256"]) or (not retained and body):
            raise ValueError("body cannot be verified: " + urlsplit(url).netloc)
        evidence = RequestRecord(
            requested_url=url,
            started_at=row["at"],
            elapsed_ms=0,
            status_code=row["status"],
            response_bytes=len(body),
            response_truncated=row["truncated"],
            content_sha256=row["sha256"],
            error=row["error"],
        )
        return FetchResult(
            url,
            final,
            row["status"],
            None,
            headers,
            body,
            row["truncated"],
            row["error"],
            evidence,
            cookie_names=tuple(row["cookie_names"]),
            robots_tags=tuple(row["robots_tags"]),
        )


def disposition(response):
    status = response.status_code
    if status and 300 <= status < 400:
        return "redirect"
    if response.error:
        return response.error
    if challenge_actions(response) != []:
        return "challenge_or_ambiguous"
    if status != 200:
        return "other_http"
    if response.truncated:
        return "truncated"
    media = response.headers.get("content-type", "").partition(";")[0].strip().lower()
    return (
        "html"
        if media in {"text/html", "application/xhtml+xml"} and response.body
        else "other_body"
    )


def excluded(policy, url):
    return [bot for bots in PANEL.values() for bot in bots if not policy.can_fetch(url, bot)]


class _HeadMetadata(MetadataHTMLParser):
    """Require a real head boundary; a quoted </head> inside a script isn't one."""

    opened = closed = invalid = False

    def handle_starttag(self, tag, attrs):
        if self.closed or self.invalid:
            return
        if not self.opened:
            self.opened = tag == "head"
            self.invalid = tag not in {"html", "head"}
            return
        if not self._inert and tag not in {
            "base",
            "link",
            "meta",
            "noscript",
            "script",
            "style",
            "template",
            "title",
        }:
            self.invalid = True
            return
        super().handle_starttag(tag, attrs)

    def handle_endtag(self, tag):
        if tag == "head" and not self._inert:
            self.closed = True
        elif self.opened and not self.closed:
            super().handle_endtag(tag)


def _head_signals(response):
    media = response.headers.get("content-type", "").partition(";")[0].strip().lower()
    if disposition(response) != "truncated" or media not in {"text/html", "application/xhtml+xml"}:
        return None
    parser = _HeadMetadata()
    if (
        not parse_static_html(parser, response.text)
        or parser.invalid
        or not (parser.opened and parser.closed)
    ):
        return None
    base = response.requested_url
    base = _http_url(base, parser.base_href or "") or base
    # Evidence of individual tags only. A partial page cannot establish absence.
    present = {
        "canonical": bool(_absolute_urls(base, filter(None, parser.canonical_urls))),
        "feed": bool(_absolute_urls(base, filter(None, parser.feeds))),
        "json_ld": parser.has_json_ld,
        "open_graph": parser.has_open_graph,
        "directives": page_directives(parser.robots_meta, None, []).value.get("meta"),
    }
    return {k: v for k, v in present.items() if v} or None


async def partial_head(receipt):
    """Offline only: verify the saved bytes before examining a truncated HTML response."""
    response = await SavedVisit([receipt]).get(receipt["url"])
    return _head_signals(response)


async def analyze(
    visit, *, classify=False, landing=None, include_partial_head=False, expanded_redirects=False
):
    rows, host = visit["requests"], visit["host"]
    origin = "https://" + host
    report = {"host": host, "end": visit["end"], "status": [r["status"] for r in rows]}
    if "dispatch" in visit:
        report["dispatches"] = len(visit["dispatch"])
    if not rows:
        return report
    if landing is not None:
        if (
            not landing.startswith("/")
            or recovery_url(origin + "/", landing, expanded=expanded_redirects) != origin + landing
        ):
            raise ValueError("invalid homepage landing")
        report["landing"] = landing
    if len(rows) > 1 and rows[1]["url"] != origin + (landing or "/"):
        raise ValueError("the first page must be the reviewed root or approved landing")
    ctx = ProbeContext(host, origin, CONFIG, SavedVisit(rows))
    robots = await RobotsProbe().collect(ctx)
    if rows[0]["status"] == 200 and not rows[0]["truncated"]:
        report["rules_sha256"] = rows[0]["sha256"]
    policy = ctx.shared.get("robots_policy")
    if policy is None:
        if len(rows) > 1:
            raise ValueError("follow-up without interpretable rules")
        reason = disposition(ctx.shared["robots_response"])
        report["rules"] = "unrecognized" if reason in ("html", "other_body") else reason
        return report
    report["rules"] = "missing" if rows[0]["status"] in (404, 410) else "parsed"
    report["root_excludes"] = excluded(policy, origin + "/")
    names = set(robots["crawler.user_agents"].value)
    report["wildcard"] = "*" in names
    report["named"] = sorted(names.intersection(set().union(*PANEL.values())))
    if extra := named_controls(robots, policy, origin + "/"):
        report["other_named"] = extra
    report["sitemaps"] = len(robots["crawler.sitemaps"].value)
    report["default_delay"] = robots["crawler.crawl_delays"].value.get("*")
    signals = robots["crawler.content_signals"].value
    if signals:
        report["preferences"] = signals
    terms = (await StaticAccessProbe().collect(ctx))["crawler.reuse_declarations"].value
    if terms:
        report["terms"] = terms
    candidate = None
    for key, row in zip(("home", "work"), rows[1:], strict=False):
        if key == "work" and row["url"] != candidate:
            raise ValueError("selection changed: " + host)
        ctx.target_url = row["url"]
        ctx.shared = {k: v for k, v in ctx.shared.items() if k.startswith("robots_")}
        await HomepageProbe().collect(ctx)
        response = ctx.shared["homepage_response"]
        p = report[key] = {"result": disposition(response)}
        # Keep the original pilot reproducible. Recovery can opt in to positive tag evidence.
        if (
            include_partial_head
            and key == "home"
            and p["result"] == "truncated"
            and (head := _head_signals(response))
        ):
            p["partial_head"] = head
        response_obs = await ResponseProbe().collect(ctx)
        for field in ("cdn", "bot_management_hints", "challenge_response"):
            if (finding := response_obs.get("infrastructure." + field)) and finding.value:
                p[field] = finding.value
        access = await StaticAccessProbe().collect(ctx)
        if response.status_code in (401, 402) and access["agent.access_declarations"].value:
            p["header_discovery"] = access["agent.access_declarations"].value["discovery"]
        if (reuse := access["crawler.reuse_declarations"].value) and reuse != terms:
            p["terms"] = reuse
        if p["result"] != "html":
            continue
        html = ctx.shared["homepage_html"]
        if key == "home":
            if classify:
                from web_openness.homepage_labels import homepage_evidence

                p["classification"] = homepage_evidence(html, host)
            if len(html) > MAX_DOCUMENT_CHARS or "\ufffd" in html:
                p["selection_limited"] = True
            candidate = choose_work(html, row["url"]) if not landing else None
            if candidate:
                report["work_url_sha256"] = hashlib.sha256(candidate.encode()).hexdigest()
                report["work_excludes"] = excluded(policy, candidate)
        else:
            p["article"] = access["human.article_evidence"].value
        native = access["agent.access_declarations"]
        p["agent"] = native.value
        meta = await MetadataProbe().collect(ctx)
        details = describe_page(ctx, meta, seed="page-v1", limit=3)
        p["profile"] = details.pop("profile")
        if key == "home" and "pages" in details:
            pages = details.pop("pages")
            p["shortlist"] = {
                **details,
                "selected": len(pages),
                "permitted": sum(page["allowed_at_selection"] for page in pages),
            }
        links = meta["agent.interface_links"].value
        if links is not None:
            p["same_site_links"] = len({link["url"] for link in links if link["same_site"]})
            p["off_site_links"] = len({link["url"] for link in links if link["same_site"] is False})
        for name in ("metadata.feeds", "agent.mcp", "agent.agent_card"):
            values = meta[name].value
            p[name.partition(".")[2]] = len(values) if values is not None else None
        p["open_search"] = (
            bool(meta["metadata.opensearch_url"].value)
            if meta["metadata.opensearch_url"].outcome in {"observed", "no_evidence"}
            else None
        )
        p["directives"] = (
            bool(meta["crawler.page_directives"].value)
            if meta["crawler.page_directives"].outcome in {"observed", "no_evidence"}
            else None
        )
        if elements := (meta["crawler.page_directives"].value or {}).get("element"):
            p["snippet_exclusions"] = elements["data-nosnippet"]
        page = await PageSignalsProbe().collect(ctx)
        pay = page["human.paywall_detected"]
        p["pay_hint"] = pay.outcome
        if pay.value:
            p["pay_markers"] = pay.value["markers"]
        p["license"] = page["legal.license"].outcome
        p["subscription"] = page["economic.subscription_required"].outcome
        p["login"] = response_obs["human.login_required"].outcome
    return report


async def replay(directory=OUT, partial=False):
    for host in frame():
        path = directory / (host + ".json.gz")
        if not path.exists() or not path.stat().st_size:
            if partial:
                continue
            if not path.exists():
                raise FileNotFoundError(path)
            yield {"host": host, "end": "interrupted", "status": []}
            continue
        with gzip.open(path) as f:
            visit = json.load(f)
        if host != visit["host"] or len(visit["requests"]) > 3:
            raise ValueError("unexpected capture")
        yield await analyze(visit)


async def main():
    lines = [json.dumps(row, sort_keys=True, separators=(",", ":")) async for row in replay()]
    REPORT.write_text("\n".join(lines) + "\n")


if __name__ == "__main__":
    asyncio.run(main())
