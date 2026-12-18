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
