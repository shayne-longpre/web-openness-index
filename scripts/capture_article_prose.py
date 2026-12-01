"""One preregistered article, one bounded real scanner pair; no CI/live retries.

Only adds an exact source-derived allowlist and passive paragraph witnesses.
Neither the production fingerprint nor its comparison/prediction is overridden.
"""

import argparse
import asyncio
import hashlib
import json
from html.parser import HTMLParser
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urljoin, urlsplit

from capture_validation import capture

from web_openness import playwright_worker
from web_openness.browser_policy import BrowserPolicyError, BrowserRequestGate
from web_openness.client import FetchResult
from web_openness.models import ObservationOutcome
from web_openness.probes.browser import BrowserProbe, _unavailable_browser

DESIGN = Path("validation/labels-2026-11-30-article-prose.json")
OUTPUT = Path("data/validation/2026-11-30-article-prose")


class Paragraphs(HTMLParser):
    """Independent passage witness; this pilot publication has one explicit article."""

    def __init__(self, region="article"):
        super().__init__()
        self.region = region
        self.skipped = []
        self.articles = 0
        self.article = False
        self.paragraph = False
        self.parts = []

    def handle_starttag(self, tag, attrs):
        if tag in {"script", "style", "template", "noscript"}:
            self.skipped.append(tag)
        if self.skipped:
            return
        if tag == self.region:
            self.articles += 1
            self.article = True
        elif self.article and tag == "p":
            self.paragraph = True
            self.parts.append([])

    def handle_endtag(self, tag):
        if self.skipped:
            if tag == self.skipped[-1]:
                self.skipped.pop()
            return
        if tag == self.region:
            self.article = False
        if tag in {"p", self.region}:
            self.paragraph = False

    def handle_data(self, data):
        if self.paragraph and not self.skipped:
            self.parts[-1].append(data)


def witnesses(html, passages, region="article"):
    parsed = Paragraphs(region)
    parsed.feed(html)
    parsed.close()
    paragraphs = [" ".join("".join(parts).split()) for parts in parsed.parts]
    if parsed.articles != 1 or parsed.article or not any(paragraphs):
        return None
    return {
        passage["id"]: any(passage["short_phrase"] in text for text in paragraphs)
        for passage in passages
    }


class ScriptSources(HTMLParser):
    def __init__(self):
        super().__init__()
        self.sources = []
        self.has_base = False
        self.inert = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag in {"template", "noscript"}:
            self.inert.append(tag)
        if self.inert:
            return
        if tag == "base" and attrs.get("href"):
            self.has_base = True
        kind = (attrs.get("type") or "").lower()
        if (
            tag == "script"
            and attrs.get("src")
            and kind in {"", "module", "text/javascript", "application/javascript"}
            and "nomodule" not in attrs
        ):
            self.sources.append(attrs["src"])

    def handle_endtag(self, tag):
        if self.inert and self.inert[-1] == tag:
            self.inert.pop()


def declared_script_gate(html, page_url, passages, basename_match):
    """Return a script only when the already-fetched body meets the frozen conditions."""
    parser = ScriptSources()
    parser.feed(html)
    parser.close()
    facts = witnesses(html, passages)
    if facts != {p["id"]: p["direct"] for p in passages}:
        return None, "missing or ambiguous article/passage baseline"
    if parser.has_base:
        return None, "relative URL base not supported by this pilot"
    origin = urlsplit(page_url)
    matches = set()
    for source in parser.sources:
        absolute = urljoin(page_url, source)
        parts = urlsplit(absolute)
        name = parts.path.rsplit("/", 1)[-1].lower()
        if (
            (parts.scheme, parts.netloc) == (origin.scheme, origin.netloc)
            and name.endswith(".js")
            and basename_match.lower() in name
        ):
            matches.add(absolute)
    if len(matches) != 1:
        return None, "no unique matching same-origin script declared"
    return matches.pop(), "eligible"


async def main(design_path=DESIGN, output=OUTPUT):
    design = json.loads(design_path.read_text())
    region = design.get("region", "article")
    if region not in {"article", "main"}:
        raise ValueError("unknown passage region")
    target = {"id": design["case"], "url": design["url"]}
    allowed = {
        urljoin(target["url"], path) for path in design["protocol"]["browser_same_origin_paths"]
    }
    receipt = {
        "design_sha256": hashlib.sha256(design_path.read_bytes()).hexdigest(),
        "browser": None,
        "direct": None,
        "authorized_browser_urls": [],
    }
    authorize = BrowserRequestGate.authorize
    extractor = region + "_fingerprint"
    fingerprint = getattr(playwright_worker, extractor)
    declared = design["protocol"].get("require_declared_script")
    if declared is not None and (not declared or region != "article" or allowed != {target["url"]}):
        raise ValueError("declared-script gate requires one article URL and a nonempty script name")
    attempted = set()
    collect = BrowserProbe.collect

    async def eligible(probe, context):
        if declared:
            page = context.shared.get("homepage_response")
            script, reason = None, "successful complete direct HTML response unavailable"
            if (
                isinstance(page, FetchResult)
                and page.status_code == 200
                and not page.error
                and not page.truncated
                and page.final_url == target["url"]
                and "text/html" in page.headers.get("content-type", "").lower()
            ):
                script, reason = declared_script_gate(
                    page.text, target["url"], design["passages"], declared
                )
            receipt["eligibility"] = reason
            if not script:
                return _unavailable_browser(reason, outcome=ObservationOutcome.SKIPPED)
            allowed.add(script)
        return await collect(probe, context)

    async def checked(gate, url, **kwargs):
        if url not in allowed:
            raise BrowserPolicyError("outside predeclared article-pilot asset list")
        if declared:
            if url in attempted or len(attempted) >= 2:
                raise BrowserPolicyError("single use of document and declared script only")
            attempted.add(url)
        if len(allowed) == 1 and receipt["authorized_browser_urls"]:
            raise BrowserPolicyError("document-only pilot already loaded its document")
        result = await authorize(gate, url, **kwargs)
        receipt["authorized_browser_urls"].append(url)
        return result

    def witness_rendered(html):
        result = fingerprint(html)
        if result is not None:
            receipt["browser"] = witnesses(html, design["passages"], region)
            receipt["browser_fingerprint"] = result
        return result

    with (
        patch.object(BrowserProbe, "collect", eligible),
        patch.object(BrowserRequestGate, "authorize", checked),
        patch.object(playwright_worker, extractor, witness_rendered),
    ):
        await capture(
            [target],
            output,
            browser_pair=True,
            browser_max_requests=design["protocol"]["browser_max_requests"],
        )
    records = json.loads((output / f"{target['id']}-inputs.json").read_text())
    for row in records:
        if (
            row["final_url"] == target["url"]
            and row["status"] == 200
            and not row["truncated"]
            and not row["error"]
            and row["text"]
        ):
            result = fingerprint(row["text"])
            if result is not None:
                receipt["direct"] = witnesses(row["text"], design["passages"], region)
                receipt["direct_fingerprint"] = result
    (output / "witnesses.json").write_text(json.dumps(receipt, indent=2) + "\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--design", type=Path, default=DESIGN)
    parser.add_argument("--output", type=Path, default=OUTPUT)
    args = parser.parse_args()
    asyncio.run(main(args.design, args.output))
