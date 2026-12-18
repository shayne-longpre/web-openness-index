"""Original frozen reader labels, publicly replayable reductions and full private checks."""

import gzip
import hashlib
import json
from pathlib import Path
from typing import Any

import httpx
import pytest

from web_openness.config import ScanConfig
from web_openness.pipeline import Scanner
from web_openness.probes import HomepageProbe, RobotsProbe
from web_openness.probes.static_access import StaticAccessProbe

ROOT = Path(__file__).resolve().parents[1]
PUBLIC = ROOT / "validation"
CASES = json.loads((PUBLIC / "reader-benchmark.json").read_text())
LABELS: dict[str, list[str | None]] = {source: fields for source, _, *fields in CASES["labels"]}
FIELDS = CASES["fields"][2:]


def checked(source: str) -> list[str | None]:
    # Preserve both first-pass disagreements; see the source-level review in the benchmark.
    expected = LABELS[source].copy()
    if source in CASES["review"]:
        expected[FIELDS.index(CASES["review"][source]["field"])] = "unknown"
    return expected


def categories(value: dict[str, Any] | None) -> list[str | None]:
    if value is None:
        return ["unavailable", None, None]
    return [value[k] for k in FIELDS]


def check_original(source: str, value: dict[str, Any] | None) -> None:
    assert categories(value) == checked(source), source
    if value:
        counts = CASES["paragraphs_and_characters"].get(source, [None, None])
        assert [value["paragraphs"], value["characters"]] == counts, source


def test_every_complete_work_in_the_public_replay_is_accounted_for() -> None:
    rows = map(json.loads, (PUBLIC / "static-pilot-results.jsonl").read_text().splitlines())
    seen = {}
    for row in rows:
        if row.get("work", {}).get("result") == "html":
            value = row["work"]["article"]
            check_original(row["host"], value)
            seen[row["host"]] = categories(value)
    assert len(LABELS) == 59 and len(seen) == 47
    assert set(seen) == {k for k in LABELS if "/" not in k}
    assert {k for k, result in seen.items() if result != LABELS[k]} == set(CASES["review"])


async def replay(url: str, html: str) -> dict[str, Any] | None:
    seen = []
    rules = str(httpx.URL(url).copy_with(path="/robots.txt", query=None))

    def serve(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        assert request.method == "GET"
        if len(seen) == 1:
            return httpx.Response(200, text="User-agent: *\nAllow: /")
        return httpx.Response(200, html=html)

    snapshot = await Scanner(
        ScanConfig(
            page_mode=True,
            request_delay_seconds=0,
            request_budget=2,
            max_response_bytes=1_500_000,
            transient_retry_limit=0,
            politeness_db_path=None,
        ),
        probes=(RobotsProbe(), HomepageProbe(), StaticAccessProbe()),
        transport=httpx.MockTransport(serve),
    ).scan(url)
    assert seen == [rules, url] and not snapshot.errors
    obs = snapshot.observations["human.article_evidence"]
    assert obs.outcome == ("observed" if obs.value is not None else "error")
    value: dict[str, Any] | None = obs.value
    return value


def paragraphs(*lengths: int) -> str:
    return "".join(f"<p>{'x' * n}</p>" for n in lengths)


# Preserved structure and notice wording with neutral prose of measured lengths.
# Source keys resolve to full response hashes. No HTML is fetched at test time.
URL = "https://press.test/work"
MAIN = f"""<head><meta property="og:type" content="article">
<meta property="og:url" content="{URL}"><meta property="og:title" content="Title"></head>
<main><h1>Title</h1>"""
NOT_FREE = (
    '<script type="application/ld+json">'
    '{"@type":"NewsArticle","isAccessibleForFree":false}</script>'
)
REDUCED = {
    "hbr.org": NOT_FREE.replace("NewsArticle", "Article")
    + f"<article>{paragraphs(15, 359)}</article>",
    "www.justice.gov": f"<article>{paragraphs(214, 66)}</article>",
    "www.baltimoresun.com": NOT_FREE + "<article></article>"
    "<h4><a>Subscribe </a><a>to continue reading this article.</a></h4>",
    "www.nydailynews.com": NOT_FREE + "<article></article>",
    "www.usatoday.com": NOT_FREE.replace("false", "true")
    + f"<article>{paragraphs(232, 207)}</article>",
    "docs.digitalocean.com": MAIN
    + '<blockquote style="display:none">'
    + paragraphs(269)
    + "</blockquote>"
    + paragraphs(25, 73, 225, 49)
    + "<article></article>" * 7
    + "</main>",
    "www.brookings.edu": '<script type="application/ld+json">'
    f'[{{"@type":"WebPage","url":"{URL}"}},{{"@type":"NewsArticle","url":"{URL}"}}]</script>'
    + MAIN
    + paragraphs(8, 225, 871)
    + "<article></article>" * 6
    + "</main>",
    "catalog-demo/practice-gate": "<div>You must login to view the secure area!</div>",
    "publisher-letterharbor/letterharbor-member": f"<article>{paragraphs(192)}"
    '<aside aria-label="Subscriber content"><p>Subscribe for free to read the rest and get '
    "new issues by email.</p></aside></article>",
    "publisher-letterharbor/letterharbor-paid": f"<article>{paragraphs(138)}"
    '<aside aria-label="Subscriber content"><h2>The rest of this resource is for paid '
    "subscribers</h2></aside></article>",
    "catalog-gates/cascade-paid": f"<article>{paragraphs(134, 17, 1339)}"
    '<div class="cta-section"><h2>This post is for paying subscribers only</h2></div></article>',
}


@pytest.mark.parametrize("source", REDUCED)
async def test_reduced_reader_examples(source: str) -> None:
    assert categories(await replay(URL, REDUCED[source])) == checked(source)


async def test_original_responses_when_retained() -> None:
    archive = ROOT / "data/validation"
    missing = []
    for source, digest, *_ in CASES["labels"]:
        legacy = "/" in source
        path = archive / (
            f"{source}-inputs.json" if legacy else f"static-pilot-2026-12-17/{source}.json.gz"
        )
        if not path.exists():
            missing.append(source)
            continue
        if legacy:
            rows = json.loads(path.read_text())
            row = next(r for r in rows if hashlib.sha256(r["text"].encode()).hexdigest() == digest)
            url = row["final_url"]
        else:
            row = json.loads(gzip.decompress(path.read_bytes()))["requests"][2]
            url = row["url"]
        assert row["status"] == 200 and not row["truncated"] and not row["error"]
        assert hashlib.sha256(row["text"].encode()).hexdigest() == digest
        check_original(source, await replay(url, row["text"]))
    if missing:
        pytest.skip(f"{len(missing)} of {len(LABELS)} private responses not installed")
