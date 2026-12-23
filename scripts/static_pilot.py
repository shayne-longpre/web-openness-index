"""One-shot, reviewed 250-host diagnostic. No credentials, scripts, retries or redirects."""

import argparse
import asyncio
import base64
import gzip
import hashlib
import json
import re
import time
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlsplit

import httpx

from web_openness.client import SiteClient
from web_openness.config import ScanConfig
from web_openness.domains import canonical_hostname, registrable_domain
from web_openness.governance import CeaseList
from web_openness.probes import HomepageProbe, RobotsProbe
from web_openness.probes.base import ProbeContext
from web_openness.probes.robots import policy_allows

ROOT = Path(__file__).resolve().parents[1]
FRAME = ROOT / "validation/static-pilot-frame.json"
OUT = ROOT / "data/validation/static-pilot-2026-12-17"
CEASE = ROOT / "examples/cease_list.txt"
CANARY = (
    "www.rfc-editor.org",
    "docs.python.org",
    "arxiv.org",
    "www.nature.com",
    "www.theguardian.com",
)
CONFIG = ScanConfig(
    request_budget=3,
    request_delay_seconds=10,
    transient_retry_limit=0,
    max_redirects=0,
    timeout_seconds=10,
    max_response_bytes=1_500_000,
    max_politeness_wait_seconds=12,
    cease_list_path=CEASE,
    page_mode=True,
)


def frame():
    if hashlib.sha256(FRAME.read_bytes()).hexdigest() != (
        "17e3c734fbdced6a8964aff05719bb13e045fc99773ab70d852137f3391c381f"
    ):
        raise ValueError("Review the changed frame before sending requests")
    groups = json.loads(FRAME.read_text())
    hosts = [h for items in groups.values() for h in items]
    if (
        len(hosts) != 250
        or len({registrable_domain(h) for h in hosts}) != 250
        or not set(CANARY).issubset(hosts)
        or any(h != canonical_hostname(h) for h in hosts)
    ):
        raise ValueError("Expected the reviewed 250 independent domains")
    order = sorted(
        set(hosts) - set(CANARY), key=lambda h: hashlib.sha256(("woi-dec17:" + h).encode()).digest()
    )
    return [*CANARY, *order]


def receipt(result):
    # Private replay data; no cookies, raw authentication challenges or general header dump.
    keep = not result.error and (
        result.requested_url.endswith("/robots.txt")
        or result.headers.get("content-type", "").partition(";")[0].strip().lower()
        in {"text/html", "application/xhtml+xml"}
    )
    saved = {
        "url": result.requested_url,
        "status": result.status_code,
        "error": result.error.partition(":")[0] if result.error else None,
        "at": result.evidence.started_at.isoformat(),
        "truncated": result.truncated,
        "sha256": result.evidence.content_sha256,
        "headers": {
            k: v
            for k, v in result.headers.items()
            if k
            in {
                "content-type",
                "cf-mitigated",
                "x-amzn-waf-action",
                "link",
                "content-usage",
                "tdm-reservation",
                "crawler-price",
                "cf-ray",
                "server",
                "x-cache",
                "x-served-by",
                "via",
                "x-amz-cf-id",
                "x-akamai-transformed",
                "akamai-grn",
                "x-cdn",
                "cf-cache-status",
            }
        },
        "robots_tags": result.robots_tags,
        "cookie_names": result.cookie_names,
        "text": result.text if keep else "",
    }
    if result.safe_redirect:
        saved["safe_redirect"] = result.safe_redirect
    if result.redirect_stop:
        saved["redirect_stop"] = result.redirect_stop
    if result.redirect_host:
        saved["redirect_host"] = result.redirect_host
    if result.failure_phase:
        saved["failure_phase"] = result.failure_phase
    # Preserve original bytes if decoding would break hash verification on replay.
    if keep and saved["text"].encode() != result.body:
        saved["body_b64"] = base64.b64encode(result.body).decode("ascii")
        saved["text"] = ""
    return saved


async def visit(host, transport, choose, row, *, config=None):
    config = config or CONFIG
    origin = "https://" + host
    cease = CeaseList.load(CEASE)
    if cease.blocks(host):
        return {"host": host, "end": "opt_out", "requests": []}
    async with SiteClient(config, transport=transport) as client:
        ctx = ProbeContext(host, origin, config, client)
        rules = origin + "/robots.txt"

        def allowed(url):
            return not CeaseList.load(CEASE).blocks(host) and (
                (url == rules and not client.records) or policy_allows(ctx, url)
            )

        client.request_allowed = allowed
        await RobotsProbe().collect(ctx)
        row["requests"].append(receipt(ctx.shared["robots_response"]))
        if not policy_allows(ctx, origin + "/"):
            row["end"] = "excluded" if "robots_policy" in ctx.shared else "rules_unknown"
            return row
        await HomepageProbe().collect(ctx)
        home = ctx.shared["homepage_response"]
        row["requests"].append(receipt(home))
        row["end"] = "home"
        if choose is None:
            return row
        if not ctx.shared.get("homepage_html") or home.truncated or home.status_code != 200:
            return row
        if any(re.search(r"\b(?:nofollow|none)\b", tag, re.I) for tag in home.robots_tags):
            row["end"] = "work_skipped"
            return row
        url = choose(ctx.shared["homepage_html"], origin + "/")
        if not url:
            row["end"] = "no_work"
            return row
        parts = urlsplit(url)
        if (
            parts.scheme != "https"
            or parts.netloc != host
            or parts.path in ("", "/", "/robots.txt")
            or parts.query
            or parts.fragment
            or not policy_allows(ctx, url)
        ):
            row["end"] = "work_skipped"
            return row
        row["requests"].append(receipt(await client.get(url)))
        row["end"] = "work"
    return row


class PilotStopped(Exception):
    pass


class Pace:
    """Limit aggregate traffic at dispatch; per-site delays also apply upstream."""

    def __init__(self, directory=None, *, interval=2.5):
        self.directory = directory or OUT
        self.interval = interval
        self.lock = asyncio.Lock()
        self.next_start = 0
        self.limits = 0

    async def wait(self):
        async with self.lock:
            while (delay := self.next_start - time.monotonic()) > 0:
                await asyncio.sleep(delay)
            if (self.directory / "STOP").exists() or self.limits >= 2:
                raise PilotStopped
            self.next_start = time.monotonic() + self.interval


class PacedTransport(httpx.AsyncHTTPTransport):
    def __init__(self, pace, *, limits=None):
        pool = {} if limits is None else {"limits": limits}
        super().__init__(trust_env=False, retries=0, http2=True, **pool)
        self.pace = pace
        self.dispatch = []
        self.next_host = 0

    async def prepare(self, request):
        return request

    async def handle_async_request(self, request):
        if (
            request.method != "GET"
            or request.url.scheme != "https"
            or request.url.userinfo
            or {"cookie", "authorization", "proxy-authorization"} & request.headers.keys()
        ):
            raise RuntimeError("Expected anonymous HTTPS GET")
        outgoing = await self.prepare(request)
        await asyncio.sleep(max(0, self.next_host - time.monotonic()))
        await self.pace.wait()
        # A complaint may have arrived during a crawl delay or global pause.
        if CeaseList.load(CEASE).blocks(request.url.host):
            raise PilotStopped
        self.dispatch.append(datetime.now(UTC).isoformat())
        # Last-moment opt-out checks can take time. Anchor both deadlines to
        # actual dispatch, not to when a queue slot was reserved.
        now = time.monotonic()
        self.pace.next_start = now + self.pace.interval
        self.next_host = now + max(
            CONFIG.request_delay_seconds, request.extensions.get("woi_interval", 0)
        )
        response = await super().handle_async_request(outgoing)
        if response.status_code == 429:
            self.pace.limits += 1
            self.pace.next_start = time.monotonic() + 60
        return response


async def main(limit):
    from web_openness.reader_access import choose_work

    hosts = frame()
    OUT.mkdir(parents=True, exist_ok=True, mode=0o700)
    pace = Pace()
    slots = asyncio.Semaphore(3)

    async def one(host):
        async with slots:
            path = OUT / (host + ".json.gz")
            if path.exists() or pace.limits >= 2 or (OUT / "STOP").exists():
                return
            # Claim before DNS: restarting never silently repeats a partial visit.
            with path.open("xb") as stream:
                transport = PacedTransport(pace)
                row = {"host": host, "end": "rules", "requests": []}
                try:
                    async with asyncio.timeout(300):
                        row = await visit(host, transport, choose_work, row)
                except (PilotStopped, TimeoutError):
                    row["end"] = "interrupted"
                row["dispatch"] = transport.dispatch
                stream.write(gzip.compress(json.dumps(row).encode(), mtime=0))
            print(host, row["end"], [r["status"] for r in row["requests"]], flush=True)

    async with asyncio.TaskGroup() as tasks:
        for host in hosts[:limit]:
            tasks.create_task(one(host))
    if pace.limits >= 2 or (OUT / "STOP").exists():
        raise SystemExit("Pilot stopped; review before continuing")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--through", type=int, choices=(5, 25, 100, 250), required=True)
    args = cli.parse_args()
    asyncio.run(main(args.through))
