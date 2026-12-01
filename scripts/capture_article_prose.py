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
from urllib.parse import urljoin

from capture_validation import capture

from web_openness import playwright_worker
from web_openness.browser_policy import BrowserPolicyError, BrowserRequestGate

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

    async def checked(gate, url, **kwargs):
        if url not in allowed:
            raise BrowserPolicyError("outside predeclared article-pilot asset list")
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
