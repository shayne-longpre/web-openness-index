"""Article text is a narrower claim than two successful navigations."""

import os
from dataclasses import replace
from datetime import UTC, datetime

import pytest

from web_openness.article_text import MAX_DOCUMENT_CHARS, article_fingerprint, main_fingerprint
from web_openness.browser_policy import BrowserRender
from web_openness.client import FetchResult
from web_openness.models import RequestRecord
from web_openness.probes.browser import _http_comparison


def test_unknown_is_not_a_different_or_unchanged_article() -> None:
    url = "https://example.org/work"
    now = datetime.now(UTC)
    direct = FetchResult(
        requested_url=url,
        final_url=url,
        status_code=200,
        http_version="HTTP/1.1",
        headers={"content-type": "text/html"},
        body=b"<article><p>Report.</p></article>",
        truncated=False,
        error=None,
        evidence=RequestRecord(
            requested_url=url, started_at=now, elapsed_ms=1, status_code=200, response_bytes=32
        ),
    )
    browser = BrowserRender(
        final_url=url,
        status_code=200,
        title=None,
        document_chars=40,
        visible_text_chars=9,
        markers={},
        observed_at=now,
        article_fingerprint=article_fingerprint("<article><p>Updated.</p></article>"),
    )
    assert _http_comparison(direct, browser)["article_paragraphs_changed"] is True
    plain = "<main><p>A report.</p></main>"
    marked = replace(
        direct, body=plain.encode(), headers={"content-type": "Text/HTML; charset=utf-8"}
    )
    rendered_main = replace(
        browser, article_fingerprint=None, main_fingerprint=main_fingerprint(plain)
    )
    same = _http_comparison(marked, rendered_main)
    assert same["main_paragraphs_changed"] is False and same["article_paragraphs_changed"] is None
    assert _http_comparison(direct, rendered_main)["main_paragraphs_changed"] is None
    for unusable in (replace(marked, truncated=True), replace(marked, final_url=url + "/other")):
        assert _http_comparison(unusable, rendered_main)["main_paragraphs_changed"] is None
    for missing in (
        None,
        replace(direct, error="timed out"),
        replace(direct, truncated=True),
        replace(direct, status_code=503),
        replace(direct, headers={"content-type": "text/plain"}),
        replace(direct, headers={"content-type": "text/plain; name=html"}),
        replace(direct, headers={"content-type": "application/nothtml"}),
        replace(direct, body=b"<article></article>"),
        replace(direct, body=b"<meta charset=windows-1252><article><p>Caf\xe9</p></article>"),
        replace(direct, final_url="https://example.org/different-work"),
        replace(
            direct,
            body=b'<article><p>Text<template shadowrootmode="open">extra</template></p></article>',
        ),
    ):
        assert _http_comparison(missing, browser)["article_paragraphs_changed"] is None
    assert (
        _http_comparison(direct, replace(browser, article_fingerprint=None))[
            "article_paragraphs_changed"
        ]
        is None
    )


@pytest.mark.parametrize(
    "html",
    [
        "<main><p>A.</p></main><main><p>B.</p></main>",
        "<main><p>Outer</p><article><p>Inner</p></article></main>",
        "<main><p>Unclosed.</p>",
        "<main><p></p><aside><p>Neighbor.</p></aside></main>",
        "<main><p>Shadow<template shadowrootmode='open'>Different.</template></p></main>",
    ],
)
def test_main_is_not_a_guess_at_missing_article_content(html: str) -> None:
    assert main_fingerprint(html) is None


@pytest.mark.parametrize(
    "block",
    [
        "<table><tr><td>Caption</td></tr></table>",
        "<div>Related</div>",
        "<aside>Ad</aside>",
        "<section><p>Nested paragraph</p></section>",
        "<hr>",
    ],
)
def test_omitted_end_tag_does_not_make_a_render_change(block: str) -> None:
    for tag, fingerprint in (("main", main_fingerprint), ("article", article_fingerprint)):
        source = f"<{tag}><p>Lead{block}Outside<p>End</p></{tag}>"
        expected = fingerprint(source.replace("Lead", "Lead</p>"))
        assert expected and fingerprint(source) == expected
        assert fingerprint(source.replace("Lead", "Edited")) != expected


def test_block_inside_an_inert_template_does_not_end_a_paragraph() -> None:
    source = "<main><p>Start <template><div>Ignored</div></template><em>here</em>.</p></main>"
    assert main_fingerprint(source) == main_fingerprint("<main><p>Start here.</p></main>")


@pytest.mark.skipif(os.getenv("WOI_BROWSER_TESTS") != "1", reason="opt-in offline Chromium")
def test_inline_prose_changes_only_the_main_comparison_in_a_real_browser() -> None:
    from playwright.sync_api import sync_playwright

    from web_openness.playwright_worker import _DOCUMENT_COUNTS_SCRIPT

    source = '<main><p>Hello <script>document.write("again ")</script>reader.</p></main>'
    with sync_playwright() as runtime:
        browser = runtime.chromium.launch()
        page = browser.new_page(offline=True)
        page.set_content(source)
        counts = page.evaluate(_DOCUMENT_COUNTS_SCRIPT, MAX_DOCUMENT_CHARS)
        assert counts["articleHtml"] == ""
        assert main_fingerprint(source) == main_fingerprint("<main><p>Hello reader.</p></main>")
        assert main_fingerprint(counts["mainHtml"]) == main_fingerprint(
            "<main><p>Hello again reader.</p></main>"
        )
        assert main_fingerprint(counts["mainHtml"]) != main_fingerprint(source)
        page.locator("main").evaluate(
            "e => e.attachShadow({mode:'open'}).innerHTML = '<p>Other view.</p>'"
        )
        assert not page.evaluate(_DOCUMENT_COUNTS_SCRIPT, MAX_DOCUMENT_CHARS)["mainHtml"]

        table = "<!doctype html><main><p>Lead<table><tr><td>Label</td></tr></table></main>"
        page.set_content(table)
        rendered = page.evaluate(_DOCUMENT_COUNTS_SCRIPT, MAX_DOCUMENT_CHARS)["mainHtml"]
        assert "</p><table>" in rendered
        assert main_fingerprint(table) == main_fingerprint(rendered)
        browser.close()


@pytest.mark.skipif(os.getenv("WOI_BROWSER_TESTS") != "1", reason="opt-in offline Chromium")
def test_open_paragraph_text_and_unsupported_shadow_content() -> None:
    from playwright.sync_api import sync_playwright

    from web_openness.playwright_worker import _DOCUMENT_COUNTS_SCRIPT

    # The public examples are not requested in CI. Ordinary text in a paragraph's
    # open shadow is measurable; an unimplemented slot model must stay unknown.
    original = "<article><p>Report.</p><p id='annotation'></p></article>"
    expected = article_fingerprint("<article><p>Report.</p><p>Updated note.</p></article>")
    with sync_playwright() as runtime:
        browser = runtime.chromium.launch()
        page = browser.new_page(offline=True)
        for child, key in (
            ("<span>Updated <em>note.</em></span>", expected),
            ("<span></span>", article_fingerprint(original)),
            ("<slot></slot>", None),
        ):
            page.set_content(original)
            page.evaluate(
                """html => document.getElementById('annotation')
                    .attachShadow({mode:'open'}).innerHTML = html""",
                child,
            )
            counts = page.evaluate(_DOCUMENT_COUNTS_SCRIPT, MAX_DOCUMENT_CHARS)
            assert article_fingerprint(counts["articleHtml"]) == key
        browser.close()
