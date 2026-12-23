"""Optional script follow-up. Plan offline; --through N fetches; --replay stays offline."""

import argparse
import asyncio
import base64
import fcntl
import gzip
import hashlib
import json
import os
import re
from dataclasses import replace
from html.parser import HTMLParser
from urllib.parse import urljoin

from web_openness.page_selection import select_pages
from web_openness.probes.provider_signals import challenge_actions
from web_openness.static_html import parse_static_html

if __package__:
    from . import pilot_followup as follow
    from .page_quality import is_interstitial, source_quality
    from .pilot_browser import SavedBrowser, asset_type, replay_key, webmcp_script
    from .pilot_sources import OUT, primary, saved_page
    from .wave_report import write
else:
    import pilot_followup as follow
    from page_quality import is_interstitial, source_quality
    from pilot_browser import SavedBrowser, asset_type, replay_key, webmcp_script
    from pilot_sources import OUT, primary, saved_page
    from wave_report import write

CONFIG = replace(follow.CONFIG, request_budget=3, max_response_bytes=1_500_000)
CACHE = OUT / "assets"
MIME = {"script": {"text/javascript", "application/javascript"}, "stylesheet": {"text/css"}}
_PINNED = re.compile(r'"((?:https:)?//[^"\s]+)"\s*,\s*"sha256-([A-Za-z0-9+/]{43}=)"')


class _Declarations(HTMLParser):
    """Never request a URL invented by a running script or supplied by a sidecar alone."""

    def __init__(self):
        super().__init__()
        self.links = []
        self.base = None
        self.inline = False
        self.pins = []

    def handle_starttag(self, tag, attrs):
        fields = dict(reversed(attrs))
        self.inline = tag == "script" and not fields.get("src")
        if tag == "base" and self.base is None:
            self.base = fields.get("href")
        if tag == "script" and fields.get("src"):
            self.links.append(("script", fields["src"]))
        if tag == "link" and "stylesheet" in (fields.get("rel") or "").lower().split():
            self.links.append(("stylesheet", fields.get("href") or ""))

    def handle_endtag(self, tag):
        if tag == "script":
            self.inline = False

    def handle_data(self, data):
        if self.inline and "modelContext" in data and "registerTool" in data:
            self.pins.extend(_PINNED.findall(data.replace(r"\/", "/")))

    def adapter_pins(self, home):
        """A conflicting declaration must not fall back to an unpinned script."""
        result = {}
        for raw, pin in self.pins:
            url = "https:" + raw if raw.startswith("//") else raw
            if webmcp_script(url) and asset_type(home, url) == "script":
                digest = base64.b64decode(pin, validate=True).hex()
                if result.setdefault(url, digest) != digest:
                    result[url] = None
        return result


def adapter(page, observed):
    """A literal predeclared module URL and SHA-256, also requested in Chromium."""
    if not any(map(webmcp_script, observed)):
        return None
    parser = _Declarations()
    if not parse_static_html(parser, page.text):
        return None
    for url, digest in parser.adapter_pins(page.requested_url).items():
        if digest and url in observed:
            return url, digest
    return None


def candidates(page, observed):
    selection = select_pages(
        page.requested_url, page.text, seed="page-v1", robots_tags=page.robots_tags
    )
    if selection.status not in {"selected", "no_candidates"} or is_interstitial(page.text):
        return []
    parser = _Declarations()
    if not parse_static_html(parser, page.text):
        return []
    available = {"script": {}, "stylesheet": {}}
    try:
        base = urljoin(page.requested_url, parser.base or "")
        pins = parser.adapter_pins(page.requested_url)
        for kind, raw in parser.links:
            url = urljoin(base, raw)
            if url in pins:
                continue  # Only the separate verified adapter path may handle these.
            if asset_type(page.requested_url, url) == kind and url != page.requested_url:
                available[kind][url] = None
    except ValueError:
        return []
    scripts = available["script"]
    if not 1 <= len(scripts) <= 3:
        return []  # Skip bundles that cannot fit the request budget.
    needed = [u for u in (*scripts, *available["stylesheet"]) if u in observed]
    return needed[:3] if set(scripts).intersection(needed) else []


async def plan():
    jobs = {}
    prior = follow.load_results()
    for target in follow.crux.plan()[0]:
        host = target["host"]
        if target["review_status"] != "eligible":
            continue
        visit = primary(target)
        if not visit or visit["end"] != "home" or len(visit["requests"]) != 2:
            continue
        row = prior.get(host, {})
        if row and (row["end"] not in {"dns", "complete"} or 429 in row["status"]):
            continue
        page = await saved_page(visit["requests"][-1])
        if not page or is_interstitial(page.text) or "captcha-sdk." in page.text.lower():
            continue
        key = replay_key(page.requested_url, page.text)
        path = OUT / "browser" / (key + ".json")
        if not path.is_file() or path.is_symlink():
            continue
        observation = json.loads(path.read_bytes())
        if observation.get("error") or observation.get("visible", {}).get("captcha"):
            continue
        observed = observation.get("candidates", [])
        pin = None
        allowed = True
        if declared := adapter(page, observed):
            module, pin = declared
            urls = [module]
            selection = select_pages(
                page.requested_url, page.text, seed="page-v1", robots_tags=page.robots_tags
            )
            allowed = selection.status in {"selected", "no_candidates"}
        elif observed and source_quality(page) == "script_shell":
            urls = candidates(page, observed)
        else:
            continue
        if urls:
            jobs[host] = dict(
                home=page.requested_url,
                host=visit["host"],
                policy=visit["requests"][0],
                html=page.text,
                key=key,
                urls=urls,
                pin=pin,
                allowed=allowed,
            )
    return jobs


def transfers(jobs):
    """One source per distinct pinned module, even when its first request fails."""
    unique = {}
    for host, job in jobs.items():
        if job["allowed"] and job["pin"]:
            unique.setdefault(job["pin"], (host, job))
    return dict(unique.values()) | {h: j for h, j in jobs.items() if j["allowed"] and not j["pin"]}


async def download(row, job, transport, *, config=CONFIG):
    urls = tuple(dict.fromkeys(job["urls"]))
    if not 1 <= len(urls) <= 3 or any(not asset_type(job["home"], url) for url in urls):
        raise ValueError("invalid asset plan")
    async with follow.allowed_client(
        row, job, transport, urls, config=config, refresh_stale=False
    ) as ctx:
        if ctx is None:
            return "rules_unavailable_or_excluded"
        for url in urls:
            if not ctx.client.request_allowed(url):
                return "excluded"
            response = await ctx.client.get(url)
            row["status"].append(response.status_code)
            mime = response.headers.get("content-type", "").partition(";")[0].strip().lower()
            if (
                response.status_code != 200
                or response.error
                or response.truncated
                or response.final_url != url
                or (job.get("pin") and response.evidence.content_sha256 != job["pin"])
                or not response.body
                or challenge_actions(response) != []
                or mime not in MIME[asset_type(job["home"], url)]
                or not (source := response.decoded_text())
                or source.encode() != response.body
                or source.lstrip().startswith("<")
            ):
                return "asset_stopped"
            row["cache"][url] = {"text": source, "sha256": response.evidence.content_sha256}
    return "complete"


def cached_pages(jobs, results):
    """Yield only the exact stored assets or bytes matching a published integrity pin."""
    by_pin = {j["pin"]: h for h, j in transfers(jobs).items() if j["pin"]}
    for host, job in jobs.items():
        source = by_pin.get(job["pin"], host)
        row = results.get(source, {})
        if (
            row.get("end") != "complete"
            or follow._paused()
            or not follow._available(host, job["host"])
        ):
            continue
        origin = jobs[source]
        if origin["key"] != row["key"] or set(row["cache"]) != set(origin["urls"]):
            raise ValueError("asset capture no longer matches this page")
        assets = {}
        for dest, url in zip(job["urls"], origin["urls"], strict=True):
            item = row["cache"][url]
            actual = hashlib.sha256(item["text"].encode()).hexdigest()
            if actual != item["sha256"] or (job["pin"] and actual != job["pin"]):
                raise ValueError("asset failed integrity check")
            assets[dest] = item["text"]
        yield host, job, assets, source != host


async def replay(jobs, results):
    directory = OUT / "browser-assets"
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    async with SavedBrowser() as browser:
        for _, job, assets, shared in cached_pages(jobs, results):
            result = await browser.observe(job["home"], job["html"], assets=assets)
            if not result.get("cached_assets"):
                continue
            result["asset_source"] = "shared_sri" if shared else "same_origin"
            write(directory / (job["key"] + ".json"), json.dumps(result, sort_keys=True) + "\n")


async def run(limit, render):
    jobs = await plan()
    cohort = {host: {"stage": "assets"} for host in follow.crux.plan()[1]}
    results = follow.runner.load_results(cohort, CACHE)
    planned = transfers(jobs)
    print(
        "Planned assets:",
        {host: len(job["urls"]) for host, job in planned.items()},
        "replay sites:",
        len(jobs),
        flush=True,
    )
    if render:
        return await replay(jobs, results)
    if not limit:
        return
    if any(
        host not in planned or row.get("key") != planned[host]["key"]
        for host, row in results.items()
    ):
        raise SystemExit("Changed asset plan or interrupted claim; review before resuming.")
    CACHE.mkdir(mode=0o700, parents=True, exist_ok=True)
    pace = follow.FollowupPace(CACHE, interval=2.75)
    follow.runner.restore_pacing(pace, results)
    for host, job in list(planned.items())[:limit]:
        if follow._paused() or (CACHE / "STOP").exists() or pace.limits:
            raise SystemExit("Check the last asset receipts before continuing.")
        if host in results or not follow._available(host, job["host"]):
            continue
        row = dict(host=host, stage="assets", key=job["key"], cache={}, rules=None, status=[])
        with (CACHE / (host + ".json.gz")).open("xb") as stream:
            transport = follow.runner.first_wave.WaveTransport(pace)
            try:
                async with asyncio.timeout(240):
                    row["end"] = await download(row, job, transport)
            except (follow.runner.pilot.PilotStopped, TimeoutError):
                row["end"] = "interrupted"
            row["dispatch"] = transport.dispatch
            stream.write(gzip.compress(json.dumps({"result": row}).encode(), mtime=0))
        print(host, row["end"], row["status"], flush=True)
        if 429 in row["status"] or row["end"] == "interrupted":
            (CACHE / "STOP").touch()
            raise SystemExit("Asset collection paused.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--through", type=int, choices=range(1, 16), default=0, metavar="N")
    modes.add_argument("--replay", action="store_true")
    modes.add_argument(
        "--compare-priority", action="store_true", help="offline six-slot comparison"
    )
    args = parser.parse_args()
    os.umask(0o077)
    if args.compare_priority:
        if __package__:
            from . import pilot_fidelity
        else:
            import pilot_fidelity
        result = asyncio.run(pilot_fidelity.benchmark())
        payload = json.dumps(result, sort_keys=True, indent=2)
        write(pilot_fidelity.PRIORITY, payload + "\n")
        print(payload)
        raise SystemExit
    with (follow.runner.first_wave.OUT / ".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        asyncio.run(run(args.through, args.replay))
