"""Offline selection controls and paired publisher examples. No network access."""

import gzip
import hashlib
import json
from importlib import import_module
from pathlib import Path

import pytest

from web_openness.reader_access import choose_work, reader_access

ROOT = Path(__file__).resolve().parents[1]
SITE = "https://press.test/"
LINK = '<a href="/articles/1">Title</a>'


def test_one_work_in_document_order_within_the_best_available_tier() -> None:
    heading = '<article><h2><a href="/issue/42">Cover</a></h2></article>'
    preferred = '<a rel="alternate Bookmark" href="edition">Edition</a>'
    assert choose_work(LINK + heading, SITE) == SITE + "issue/42"
    html = LINK + heading + preferred + preferred.replace("edition", "next")
    assert choose_work(html + '<base href="/news/">', SITE) == SITE + "news/edition"
    assert choose_work(html + '<base href="https://elsewhere.test/">', SITE) is None
    assert choose_work('<h2><a href="/every-word-matters">Title</a></h2>', SITE)
    assert choose_work('<a href="/about-our-team">About</a>', SITE) is None


@pytest.mark.parametrize(
    "href",
    [
        "/",
        "/articles/1?",
        "/articles/1#more",
        "/articles/1?tracking=1",
        "/articles/../other",
        "/articles/%2Fadmin",
        "/articles/sign-out",
        "/subscribe/1",
        "/wp-login.php",
        "/articles/1.pdf",
        "/cart/add",
        "http://press.test/articles/1",
        "//elsewhere.test/articles/1",
        "//press.test:8443/articles/1",
        "//user@press.test/articles/1",
        "//[invalid",
        "javascript:x",
    ],
)
def test_reject_unsafe_or_non_work_permalinks(href: str) -> None:
    link = f'<a rel="bookmark" href="{href}">Title</a>'
    assert choose_work(link, SITE) is None
    assert choose_work(link + LINK, SITE) == SITE + "articles/1"


@pytest.mark.parametrize(
    "html",
    [
        LINK + '<meta name="robots" content="noindex, NOFOLLOW">',
        '<meta name="WebOpennessObservatory" content="none">' + LINK,
        f"<nav>{LINK}</nav>",
        f"<form>{LINK}</form>",
        f"<template>{LINK}</template>",
        f"<div hidden><div></div>{LINK}</div>",
        LINK.replace("href", 'rel="ugc nofollow" href'),
        LINK.replace("href", 'onclick="go()" href'),
        LINK.replace("href", "download href"),
        LINK.replace("href", 'ping="/count" href'),
    ],
)
def test_do_not_follow_opt_out_inert_or_action_links(html: str) -> None:
    assert choose_work(html, SITE) is None


@pytest.mark.parametrize("suffix", ["<![bad]>", "\ufffd", " " * 500_001])
def test_malformed_or_oversize_input_is_not_negative_evidence(suffix: str) -> None:
    html = LINK + "<article><p>Some text</p></article>" + suffix
    assert choose_work(html, SITE) is None
    assert set(reader_access(html, SITE).values()) == {"unknown", None}


def test_count_only_the_primary_article_and_drop_nonreading_regions() -> None:
    html = """
    <article><p>Another article card.</p></article>
    <article><header><h1>Title</h1></header><p>First<br>  <em>line.</em></p>
      <div hidden><div></div><p>Hidden</p></div><aside><p>Ad</p></aside>
      <form><p>Join now</p></form><figure><p>Caption</p></figure>
      <p>Please sign in to continue reading.</p></article>"""
    assert reader_access(html, SITE) == {
        "prose": "short",
        "paragraphs": 1,
        "characters": len("First line."),
        "notice": "sign_in",
        "free_declaration": "unstated",
    }


@pytest.mark.parametrize(
    "html",
    [
        "<main><p>No article</p></main>",
        "<article><p>Unclosed</p>",
        "<article></article>" * 2,
        "<article><article></article></article>",
        '<article><template shadowrootmode="open"></template></article>',
    ],
)
def test_no_unambiguous_article_means_unknown_not_empty(html: str) -> None:
    result = reader_access(html, SITE)
    assert result["prose"] == "unknown" and result["characters"] is None


_META = f"""<head><meta property="og:type" content="article">
<meta property="og:url" content="{SITE}"><meta property="og:title" content="A story"></head>"""
_STORY = "<main><header><h1>A <em>story</em></h1></header>" + f"<p>{'x' * 200}</p>" * 2
_CARDS = "<article><h2>Another story</h2><p>Summary</p></article>" * 3


def test_main_requires_a_publisher_declared_article_and_excludes_related_cards() -> None:
    for extra in ("", _CARDS + "<ul><li><p>A related headline</p></li></ul>"):
        result = reader_access(_META + _STORY + extra + "</main>", SITE)
        assert result["prose"] == "substantial"
        assert (result["paragraphs"], result["characters"]) == (2, 400)


@pytest.mark.parametrize(
    "html",
    [
        _STORY,
        _META.replace("article", "website") + _STORY,
        _META.replace(SITE, SITE + "elsewhere") + _STORY,
        _META.replace("A story", "Another title") + _STORY,
        "<template>" + _META + "</template>" + _STORY,
        _META + _STORY + "<h1>A story</h1>",
        _META + _STORY + "</main><main>",
        _META + _STORY.replace("xx", "x", 1) + _CARDS,
    ],
)
def test_a_generic_main_or_a_list_of_story_cards_is_not_article_prose(html: str) -> None:
    assert reader_access(html + "</main>", SITE)["prose"] == "unknown"


def test_original_declared_main_articles_when_retained(monkeypatch: pytest.MonkeyPatch) -> None:
    # Both responses also identify a NewsArticle in JSON-LD. The second page has
    # six related-story cards marked as articles outside the article text.
    monkeypatch.syspath_prepend(str(ROOT))
    pilot = import_module("scripts.static_pilot")
    hosts = pilot.frame()
    for position, paragraphs, chars, digest in (
        (23, 28, 8400, "08eb7cc7a311c10108d51bbac9e3e3ca72c6ba22a9b823d31b0b226fe789eddf"),
        (39, 36, 21950, "336554954c1d74ff0fdac14de3420046b6ecc780117d83797e18867220753489"),
    ):
        path = pilot.OUT / (hosts[position - 1] + ".json.gz")
        if path.is_file() and path.stat().st_size:
            page = json.loads(gzip.decompress(path.read_bytes()))["requests"][2]
            assert hashlib.sha256(page["text"].encode()).hexdigest() == digest
            result = reader_access(page["text"], page["url"])
            assert (result["paragraphs"], result["characters"]) == (paragraphs, chars)


@pytest.mark.parametrize(
    ("declaration", "expected"),
    [("true", "yes"), ("false", "no"), ("[true,false]", "unknown"), ("null", "unknown")],
)
def test_even_substantial_paragraphs_do_not_establish_free_or_complete_access(
    declaration: str, expected: str
) -> None:
    schema = f"""<script type="application/ld+json">[
      {{"@type":"Article","isAccessibleForFree":{declaration}}},
      {{"@type":"Article","url":"https://elsewhere.test/","isAccessibleForFree":true}}
    ]</script>"""
    body = f"<p>{'a' * 200}</p><p>{'b' * 200}</p>"
    html = schema + "<article>" + body + "</article><h2>Subscribe to continue reading.</h2>"
    result = reader_access(html, SITE)
    assert (result["prose"], result["notice"], result["free_declaration"]) == (
        "substantial",
        "subscription",
        expected,
    )
    assert reader_access(html.replace("bb", "b", 1), SITE)["prose"] == "short"


def test_free_signup_is_distinct_from_paid_access_or_a_marketing_link() -> None:
    prompt = "<p>Subscribe for free to read the rest and get new issues by email.</p>"
    result = reader_access("<article>" + prompt + "</article>", SITE)
    assert (result["notice"], result["prose"]) == ("free_registration", "none")
    assert reader_access("<div hidden>" + prompt + "</div>", SITE)["notice"] == "none"
    assert reader_access("<p>Subscribe for free to our newsletter.</p>", SITE)["notice"] == "none"


def test_notice_only_paragraphs_are_not_article_prose() -> None:
    prompts = """<p>Subscribe to <em>continue</em> reading.</p>
    <p>You've reached your free article limit for this month.</p>
    <p>To read this article, purchase an All-Access Pass.</p>
    <p>Become a member to unlock the rest of this story.</p>"""
    result = reader_access(f"<article>{prompts}</article>", SITE)
    assert (result["prose"], result["characters"]) == ("none", 0)
    html = "<article><p>Do not subscribe to continue reading.</p></article>"
    result = reader_access(html, SITE)
    assert (result["prose"], result["notice"]) == ("short", "none")


def test_omitted_paragraph_end_tags_cannot_turn_a_teaser_into_substantial_prose() -> None:
    html = f"<article><p>A<p>B<div>{'x' * 400}</div></article>"
    value = reader_access(html, SITE)
    assert (value["prose"], value["paragraphs"], value["characters"]) == ("short", 2, 2)


def test_iframe_fallback_evidence_is_not_the_host_articles_text_or_offer() -> None:
    frame = "<iframe><p>Subscribe to continue reading.</p><p>Other text</p></iframe>"
    value = reader_access(f"<article><p>Story</p>{frame}</article>", SITE)
    assert (value["paragraphs"], value["characters"], value["notice"]) == (1, 5, "none")


def test_sign_in_does_not_resolve_contradictory_free_and_paid_notices() -> None:
    login = "<p>Sign in to continue reading.</p>"
    paid = (
        '<aside aria-label="Subscriber content">'
        "<h2>The rest of this article is for paid subscribers.</h2></aside>"
    )
    free = "<p>Subscribe for free to read the rest.</p>"
    assert reader_access(paid + login, SITE)["notice"] == "both"
    assert reader_access(paid + login + free, SITE)["notice"] == "unknown"
    assert reader_access(free + paid, SITE)["notice"] == "unknown"


def test_public_publisher_reductions() -> None:
    cases = json.loads((ROOT / "validation/paywall-transfer.json").read_text())["cases"]
    for name, prose, notice in (
        ("africa-paid", "none", "paid"),
        ("africa-free", "short", "none"),
        ("tangle-friday", "short", "subscription"),
        ("tangle-monday", "short", "none"),
        ("habitat-article", "unknown", "paid"),
        ("habitat-control", "unknown", "none"),
    ):
        case = cases[name]
        result = reader_access(case["html"], case["url"])
        assert (result["prose"], result["notice"]) == (prose, notice), name


def test_original_responses_when_retained() -> None:
    pages = json.loads((ROOT / "validation/page-pairs.json").read_text())["pages"]
    receipts = {row["source"]: row for row in pages}
    for row in json.loads((ROOT / "validation/publisher-receipts.json").read_text()):
        receipts["publisher-letterharbor/" + row["case"]] = row
    for source, prose, notice, free in (
        ("publisher-letterharbor/letterharbor-index", "unknown", "none", "unstated"),
        ("publisher-letterharbor/letterharbor-free", "substantial", "none", "unstated"),
        ("publisher-letterharbor/letterharbor-member", "short", "free_registration", "unstated"),
        ("publisher-letterharbor/letterharbor-paid", "short", "paid", "unstated"),
        ("release-check/disconnect-paid", "substantial", "paid", "unstated"),
        ("release-pair/disconnect-free", "substantial", "none", "unstated"),
        ("access-contrast/new-scientist-free", "substantial", "none", "yes"),
        ("access-declaration/new-scientist-paid", "substantial", "none", "no"),
        ("access-holdout/tangle-friday", "substantial", "subscription", "unstated"),
        ("access-holdout-pair/tangle-monday", "substantial", "none", "unstated"),
        ("2026-11-28/simon", "unknown", "none", "unstated"),
    ):
        path = ROOT / "data/validation" / (source + "-inputs.json")
        if not path.exists():
            continue
        receipt = receipts[source]
        url = receipt["url"]
        rows = json.loads(path.read_text())
        page = next(row for row in rows if row["requested_url"] == url)
        html = page["text"]
        assert page["status"] == 200 and not page["truncated"]
        assert hashlib.sha256(html.encode()).hexdigest() == receipt["sha256"], source
        result = reader_access(html, url)
        observed = (result["prose"], result["notice"], result["free_declaration"])
        assert observed == (prose, notice, free), source
        if source.endswith("letterharbor-index"):
            assert (
                choose_work(html, url) == url + "issues/issue-48-the-two-hour-publishing-routine/"
            )
        if source.endswith("/simon"):
            assert choose_work(html, url) == url + "2026/Nov/28/code-driven-ai-illustrations/"
