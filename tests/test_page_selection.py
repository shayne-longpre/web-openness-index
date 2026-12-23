"""Work candidates, not visits. The frozen pilot's first-link rule has separate tests."""

import pytest

from web_openness.page_selection import PageSelection, select_pages

HOME = "https://press.test/"
LINK = '<a href="/articles/a">Title</a>'


def test_hash_sample_is_nested_and_independent_of_link_order_and_repetition() -> None:
    links = [f'<a href="/articles/{i}">Text</a>' for i in range(300)]
    expected = select_pages(HOME, "".join(links), seed="panel", limit=3)
    assert expected.status == "selected" and expected.tier == "story_path"
    assert len(set(expected.urls)) == 3 and expected.eligible == 300
    assert expected.probability == 0.01
    repeated = "".join(reversed(links)) + links[0].replace('"/', f'"{HOME}')
    assert select_pages(HOME, repeated, seed="panel", limit=3) == expected
    assert select_pages(HOME, repeated, seed="panel").urls == expected.urls[:1]
    assert select_pages(HOME, repeated, seed="other").urls[0] not in expected.urls


def test_only_distinct_links_in_the_strongest_nonempty_tier_are_in_the_draw() -> None:
    heading = '<article><h2><a href="/42">Cover</a></h2></article>'
    blocked = '<a rel="bookmark nofollow" href="/43">Paid</a>'
    page = LINK + heading + blocked + heading
    one = select_pages(HOME, page, seed="a", limit=2)
    assert one == PageSelection("selected", (HOME + "42",), 1, "article_heading")
    assert one.probability == 1.0
    page += '<base href="/news/"><a rel="bookmark" href="local">Local</a>'
    chosen = select_pages(HOME, page, seed="a")
    assert chosen == PageSelection("selected", (HOME + "news/local",), 1, "permalink")


@pytest.mark.parametrize(
    "href",
    [
        "https://other.test/articles/1",
        "//press.test:0/articles/1",
        "//me@press.test/articles/1",
        "//@press.test/articles/1",
        "https:///articles/1",
        "/news/",
        "/index.html",
        "/articles/",
        "/articles/pay",
        "/subscribe/now",
        "/articles/../logout",
        "/articles/1?session=x",
        "/articles/1#pricing",
        "/articles/%2Flogout",
        "/articles/1.pdf",
        "/articles/1;session",
    ],
)
def test_nonworks_and_unsafe_destinations_are_not_permalinks(href: str) -> None:
    fake = f'<a rel="bookmark" href="{href}">Link</a>'
    assert select_pages(HOME, fake + LINK, seed="a").urls == (HOME + "articles/a",)


@pytest.mark.parametrize(
    "page",
    [f"<{tag}>{LINK}</{tag}>" for tag in ("template", "iframe", "title", "form", "button", "nav")]
    + [f"<div hidden>{LINK}</div>", LINK.replace("href", 'rel="ugc" href')],
)
def test_empty_eligible_frame_is_distinct_from_unavailable(page: str) -> None:
    result = select_pages(HOME, page, seed="a")
    assert result == PageSelection("no_candidates")
    assert result.probability is None


def test_unavailable_service_and_follow_policy_are_not_negative_results() -> None:
    for source in (None, " ", LINK + "<![bad]>", LINK + "\ufffd", LINK + "x" * 1_500_000):
        assert select_pages(HOME, source, seed="a").status == "unavailable"
    for root in (HOME + "story", "http://press.test/", "https://me@press.test/"):
        assert select_pages(root, LINK, seed="a").status == "unavailable"
    foreign = '<base href="https://other.test/">'
    assert select_pages(HOME, foreign + LINK, seed="a").status == "unavailable"
    assert select_pages(HOME, LINK, seed="a", service_only=True).status == "service_only"
    html = LINK + " " * 500_000
    assert select_pages(HOME, html, seed="a").status == "selected"
    html += '<meta name="robots" content="nofollow">'
    assert select_pages(HOME, html, seed="a").status == "no_follow"
    assert select_pages(HOME, LINK, seed="a", robots_tags=("none",)).status == "no_follow"
    assert select_pages(HOME, LINK, seed="a", robots_tags=("noindex",)).urls


@pytest.mark.parametrize("seed,limit", [("", 1), ("x", 0), ("x", 11), ("x", True)])
def test_request_a_bounded_sample_with_a_recordable_seed(seed: str, limit: int) -> None:
    with pytest.raises(ValueError):
        select_pages(HOME, LINK, seed=seed, limit=limit)


@pytest.mark.parametrize(
    ("link", "tier"),
    [
        ('<article><a href="/42"><h2>Title</h2></a></article>', "article_heading"),
        ('<a href="/42" itemprop="url headline">Title</a>', "article_heading"),
        ('<a href="/world/a-real-headline"><h3>Title</h3></a>', "story_path"),
        ('<a href="/wiki/Cold_War">History</a>', "document_path"),
        ('<a href="/questions/1234/what-is-html">Details</a>', "document_path"),
        ('<a href="/t/why-read-a-book/99">Discussion</a>', "document_path"),
        ('<a href="/docs/guide/intro">Read</a>', "document_path"),
        ('<a href="/news/2026/123456">News</a>', "document_path"),
    ],
)
def test_v2_cards_and_document_paths_are_opt_in(link: str, tier: str) -> None:
    assert select_pages(HOME, link, seed="p").status == "no_candidates"
    selection = select_pages(HOME, link, version=2, seed="p")
    assert selection.tier == tier and selection.probability == 1.0


def test_v2_selection_is_nested_and_does_not_sample_other_tiers() -> None:
    cards = [f'<article><a href="/{i}"><h2>Title</h2></a></article>' for i in range(10)]
    weaker = '<a href="/wiki/Cold_War">History</a>'
    draw = select_pages(HOME, "".join(cards) + weaker, seed="draw", version=2, limit=3)
    reverse = select_pages(HOME, cards[0] + "".join(reversed(cards)), seed="draw", version=2)
    assert draw.probability == 0.3 and draw.urls[:1] == reverse.urls
    assert reverse.eligible == 10 and reverse.tier == "article_heading"


@pytest.mark.parametrize(
    "attrs",
    [
        'href="/products/blue-shirt"',
        'href="/docs/checkout/now"',
        'href="/news/verify/12345"',
        'href="/article-a-valid-url" rel="nofollow"',
        'href="/wiki/Title" data-action="send"',
        'href="/wiki/Title" download',
        'href="/wiki/Title" role="button"',
        'href="//outside.test/wiki/Title"',
        'href="/wiki/Title?ref=private"',
        'href="/wiki/Title#section"',
        'href="/products/../wiki/Title"',
        'href="/wiki/%2e%2e"',
    ],
)
def test_v2_does_not_promote_ineligible_links_wrapping_headings(attrs: str) -> None:
    card = f"<article><a {attrs}><h2>Title</h2></a></article>"
    assert select_pages(HOME, card, seed="p", version=2).status == "no_candidates"


def test_v2_reviews_complete_public_locale_landings_only() -> None:
    home = "https://www.example.org/en-us/"
    article = '<article><a href="42"><h3>Title</h3></a></article>'
    html = article + " " * 1_500_000
    assert select_pages(home, html, seed="p").status == "unavailable"
    assert select_pages(home, html, seed="p", version=2).urls == (home + "42",)
    blocked = html + '<meta name="robots" content="nofollow">'
    assert select_pages(home, blocked, seed="p", version=2).status == "no_follow"
    assert select_pages(home + "account", article, seed="p", version=2).status == "unavailable"
    assert select_pages(HOME, "<nav>" + article + "</nav>", seed="p", version=2).urls == ()
    assert (
        select_pages(
            HOME, '<article><a href="/42"></a><h2>Other</h2></article>', version=2, seed="p"
        ).urls
        == ()
    )
    with pytest.raises(ValueError, match="selection version"):
        select_pages(HOME, article, seed="p", version=4)


@pytest.mark.parametrize(
    ("path", "kind"),
    [
        ("articles/a", "article"),
        ("en-gb/news/a-new-study", "article"),
        ("products/shirt-blue", "product"),
        ("fr/products/4532", "product"),
        ("threads/discussion-title.523/", "discussion"),
        ("t/read-this/29", "discussion"),
        ("questions/512/how-to-read", "discussion"),
        ("guide/how-to-measure-this", "reference"),
        ("manual/en/intro.html", "reference"),
        ("wiki/Fall", "reference"),
        ("videos/season-a/the-full-episode", "video"),
    ],
)
def test_v3_uses_declared_detail_links_and_reports_hints(path: str, kind: str) -> None:
    anchor = f'<a href="{HOME}{path}">Read</a>'
    draw = select_pages(HOME, anchor, seed="x", version=3)
    assert draw.urls == (HOME + path,)
    assert draw.kinds == (kind,)
    assert draw.probability == 1


def test_v3_preserves_the_v2_draw_even_when_a_product_looks_like_a_story() -> None:
    text = '<article><a href="/products/best-selling-book"><h2>Book</h2></a></article>' + LINK
    for version in (2, 3):
        draw = select_pages(HOME, text, version=version, seed="x")
        assert draw.urls == (HOME + "articles/a",)
        assert draw.eligible == 1 and draw.tier == "story_path"


@pytest.mark.parametrize(
    "attrs",
    [
        'href="/products/all"',
        'href="/products/blue/checkout"',
        'href="/products/add-to-cart"',
        'href="/products/quick-view"',
        'href="/products/blue?variant=4"',
        'href="/products/x%2Fbuy"',
        'href="/products/123" rel="nofollow"',
        'href="/products/123" data-turbo-method="post"',
        'href="/products/123" data-action="purchase"',
        'href="/products/123" onclick="purchase()"',
        'href="//unrelated.test/products/123"',
        'href="/docs/delete"',
        'href="/threads/12/vote"',
        'href="/forum/42"',
        'href="/topics/42-local-news"',
        'href="/t/topic-name"',
        'href="/videos/123/watch" download',
    ],
)
def test_v3_does_not_turn_an_action_or_listing_into_a_detail(attrs: str) -> None:
    assert select_pages(HOME, f"<a {attrs}>Open</a>", version=3, seed="x").status == "no_candidates"
