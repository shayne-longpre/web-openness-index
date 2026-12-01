"""Diagnose the saved article offline; --prepare fetches only its pinned GitHub source.

No production visits. All browser requests are intercepted; only preregistered
publication files can be fulfilled. The banner is never fetched or synthesized.
"""

import argparse
import asyncio
import hashlib
import json
import mimetypes
from pathlib import Path
from urllib.parse import urlparse

import httpx
from capture_article_prose import DESIGN, OUTPUT, witnesses
from playwright.async_api import async_playwright

from web_openness.article_text import MAX_DOCUMENT_CHARS, article_fingerprint
from web_openness.playwright_worker import _DOCUMENT_COUNTS_SCRIPT

ARCHIVE = OUTPUT / "pinned-files"
BANNER = "/content/media/sb/thumb.png"
ORIGIN = "https://article-prose.invalid"
RECEIPT = Path("validation/receipts-2026-11-30-article-prose.json")
DIAGNOSTIC = Path("validation/diagnostic-2026-11-30-article-prose.json")


def manifest(design):
    return {
        path: path + "index.html" if path.endswith("/") else path
        for path in design["protocol"]["browser_same_origin_paths"]
    }


def prepare(design):
    """Fetch exactly eight publisher-repository files. Never visit the live origin."""
    ARCHIVE.mkdir(parents=True, exist_ok=False)
    base = f"https://raw.githubusercontent.com/ncase/blog/{design['revision']}/docs"
    total = 0
    with httpx.Client(timeout=10, follow_redirects=False) as client:
        for name in manifest(design).values():
            with client.stream("GET", base + name) as response:
                response.raise_for_status()
                body = bytearray()
                for chunk in response.iter_bytes(8192):
                    total += len(chunk)
                    if len(body) + len(chunk) > 250_000 or total > 500_000:
                        raise ValueError("source bundle outside pilot bounds")
                    body.extend(chunk)
            target = ARCHIVE / name.lstrip("/")
            target.parent.mkdir(exist_ok=True, parents=True)
            with target.open("xb") as out:
                out.write(body)


async def replay(design):
    files = {
        path: (ARCHIVE / name.lstrip("/")).read_bytes() for path, name in manifest(design).items()
    }
    docpath = urlparse(design["url"]).path
    hashes = {path: hashlib.sha256(body).hexdigest() for path, body in files.items()}
    if hashes[docpath] != json.loads(RECEIPT.read_text())["direct"]["html_sha256"]:
        raise ValueError("published HTML differs from the pinned archive")
    if DIAGNOSTIC.exists() and hashes != json.loads(DIAGNOSTIC.read_text())["files_sha256"]:
        raise ValueError("source bundle differs from the archived file hashes")
    summary = {
        "mode": "offline_pinned_source_diagnostic",
        "files_sha256": hashes,
        "conditions": [],
    }
    async with async_playwright() as pw:
        browser = await pw.chromium.launch()
        try:
            for pending in (False, True):
                context = await browser.new_context(service_workers="block")
                page = await context.new_page()
                errors = []
                permitted = []
                banner_held = []
                page.on("pageerror", lambda err, collected=errors: collected.append(str(err)[:250]))

                async def route(req, *, waiting=pending, allowed=permitted, held=banner_held):
                    parsed = urlparse(req.request.url)
                    if parsed.netloc != "article-prose.invalid" or parsed.scheme != "https":
                        await req.abort()
                    elif parsed.path == BANNER and waiting:
                        # Leave the image in flight through initial measurement.
                        # Its response is never sent, not even after measurement.
                        held.append(req)
                    elif parsed.path in files and len(allowed) < 10:
                        allowed.append(parsed.path)
                        await req.fulfill(
                            body=files[parsed.path],
                            content_type=mimetypes.guess_type(manifest(design)[parsed.path])[0],
                        )
                    else:
                        await req.abort()

                await context.route("**/*", route)
                await page.goto(ORIGIN + docpath, wait_until="domcontentloaded")
                await page.wait_for_timeout(500)
                values = await page.evaluate(_DOCUMENT_COUNTS_SCRIPT, MAX_DOCUMENT_CHARS)
                facts = await page.evaluate("""() => ({
                    bannerComplete: document.querySelector('#splash_image_banner').complete,
                    bannerNaturalWidth: document.querySelector('#splash_image_banner').naturalWidth,
                    nutshellButtons: document.querySelectorAll('.nutshell-expandable').length,
                    polarizationHeading: [...document.querySelectorAll('article h1')].some(
                        x => x.textContent.trim() === ': Notes on Polarization')
                })""")
                html = values["articleHtml"]
                summary["conditions"].append(
                    {
                        "banner": "pending" if pending else "blocked",
                        "fulfilled_urls": len(permitted),
                        "fulfilled_source_bytes": sum(len(files[p]) for p in permitted),
                        "passages": witnesses(html, design["passages"]),
                        "fingerprint": article_fingerprint(html),
                        "facts": facts,
                        "page_errors": errors,
                    }
                )
                for held in banner_held:
                    await held.abort()
                await context.close()
        finally:
            await browser.close()
    return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prepare", action="store_true", help="fetch only the pinned GitHub files")
    parser.add_argument(
        "--save-diagnostic", action="store_true", help="write a new diagnostic receipt"
    )
    args = parser.parse_args()
    spec = json.loads(DESIGN.read_text())
    if args.prepare:
        prepare(spec)
    else:
        result = json.dumps(asyncio.run(replay(spec)), indent=2)
        if args.save_diagnostic:
            with DIAGNOSTIC.open("x") as out:
                out.write(result + "\n")
        else:
            print(result)
