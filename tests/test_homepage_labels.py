"""Only self-scoped typed declarations and corroborated homepage metadata qualify."""

import json

import pytest

from web_openness.homepage_labels import homepage_evidence

HOST = "example.org"
ROOT = "https://example.org/"
SCHEMA = "https://schema.org"


def script(data: object) -> str:
    return f'<script type="application/ld+json">{json.dumps(data)}</script>'


@pytest.mark.parametrize(
    ("kind", "function", "topic"),
    [
        ("CollegeOrUniversity", "education", "education"),
        ("BankOrCreditUnion", "finance", "finance"),
        ("TravelAgency", "travel", "travel"),
        ("NewsMediaOrganization", "publisher", None),
        ("GovernmentOrganization", "government", None),
        ("OnlineStore", "commerce", None),
        ("MedicalOrganization", None, "health"),
    ],
)
def test_same_host_schema_types_do_not_imply_a_general_topic(
    kind: str, function: str | None, topic: str | None
) -> None:
    node = {
        "url": ROOT,
        "@id": ROOT + "#organization",
        "@type": ["Organization", SCHEMA + "/" + kind],
    }
    markup = script({"@context": SCHEMA, "@graph": [node, {"@type": "Store"}]})
    assert homepage_evidence(markup, HOST) == {
        "status": "declared" if function and topic else "hint",
        "function": function,
        "topic": topic,
        "signals": ["jsonld:" + kind],
    }


@pytest.mark.parametrize(
    "other",
    [
        {"url": "https://www.example.org/"},
        {"url": "https://tenant.example.org/"},
        {"url": "https://example.org/promo"},
        {"url": ROOT + "?token=not-for-export"},
        {"url": "https://example.org@third-party.example/"},
        {"url": [ROOT]},
        {"@id": "https://third-party.example/#org"},
        {"@context": {"@vocab": "https://third-party.example/"}},
        {"@type": "https://other.example/School"},
        {"@type": ["Organization", {"@type": "School"}]},
    ],
)
def test_reject_aliases_unrelated_entities_and_other_vocabularies(other: dict[str, object]) -> None:
    node = {"@type": "School", "url": ROOT, **other}
    assert homepage_evidence(script({"@context": SCHEMA, "@graph": [node]}), HOST) is None


def test_nested_products_and_malformed_declarations_are_not_homepage_evidence() -> None:
    org = {"@type": "School", "@context": SCHEMA, "url": ROOT}
    data = script({"@context": SCHEMA, "@type": "Article", "author": org})
    data += script({"@context": "https://other.example", "@graph": [org]})
    data += script({"@type": "School", "url": ROOT})
    data += script(org).replace('"@type":', '"@type": "Store","@type":')
    data += '<script type="application/ld+json">{</script>'
    data += f"<template>{script(org)}</template><noscript>{script(org)}</noscript>"
    assert homepage_evidence(data, HOST) is None


@pytest.mark.parametrize(
    ("title", "description", "function", "topic"),
    [
        ("Free online games", "Come play free games", "games", "games"),
        ("Web Hosting", "Get started with cloud hosting today", "hosting", "technology"),
        (
            "Noticias deportivas de España",
            "Las últimas noticias deportivas de hoy",
            "publisher",
            "sports",
        ),
        ("La boutique en ligne", "Boutique en ligne de vêtements", "commerce", "shopping"),
        (
            "Letzte Ausgabe: Aktuelle Nachrichten",
            "Aktuelle Nachrichten aus Europa",
            "publisher",
            "news",
        ),
        ("Últimas notícias de hoje", "Leia as últimas notícias do dia", "publisher", "news"),
        ("Последние новости мира", "Последние новости за сегодня", "publisher", "news"),
    ],
)
def test_distinct_title_and_description(
    title: str, description: str, function: str, topic: str
) -> None:
    html = f'<title>{title}</title><meta property="og:description" content="{description}">'
    evidence = homepage_evidence(html, HOST)
    assert evidence and evidence["status"] == "corroborated"
    assert (evidence["function"], evidence["topic"]) == (function, topic)


def test_title_variants_are_one_source_and_text_is_not_exported() -> None:
    html = (
        "<title>Example — Web Hosting</title>"
        '<meta property="og:title" content="Cloud hosting for secret@example.org">'
        '<meta name="description" content="Example: web hosting!">'
        '<body><meta name="description" content="Discover new cloud hosting plans">'
        "<p>Latest news and online courses</p>"
    )
    assert homepage_evidence(html, HOST) == {
        "status": "hint",
        "function": "hosting",
        "topic": "technology",
        "signals": ["description:hosting", "title:hosting"],
    }


def test_conflicting_metadata_does_not_pick_a_winner() -> None:
    html = script({"@context": SCHEMA, "@type": "School", "url": ROOT})
    result = homepage_evidence(html + "<title>Cloud hosting</title>", HOST)
    assert result and result["status"] == "conflict"
    assert result["function"] is result["topic"] is None


def test_reviews_publisher_is_not_automatically_a_general_news_site() -> None:
    html = (
        "<title>Product reviews and latest news</title>"
        '<meta name="description" content="Read the latest news about tech">'
    )
    result = homepage_evidence(html, HOST)
    assert result and result["status"] == "hint"
    assert result["function"] == "publisher" and result["topic"] is None


def test_declaration_and_different_text_specialty_do_not_merge() -> None:
    html = "<title>Health news</title>" + '<meta name="description" content="World news">'
    result = homepage_evidence(html, HOST)
    assert result and result["status"] == "conflict" and result["topic"] is None


@pytest.mark.parametrize(
    "html",
    [
        None,
        "<title>Online store</title>\ufffd",
        "<title>Online store</title>" + "a" * 1_500_000,
        "<title>Just a moment - Online Store</title>",
        "<title>This domain is for sale | Online Store</title>",
        "<title>Not an online store</title>",
        "<title>News, technology and shop</title>",
        "<template><title>Web hosting</title></template><p>Web hosting</p>",
        "<html><body><title>Web hosting</title></body></html>",
        '<script>let x = "<title>Web hosting</title>"</script>',
        '<meta name="keywords" content="Cloud hosting">',
    ],
    ids=[
        "none",
        "lossy",
        "oversize",
        "gate",
        "parking",
        "negation",
        "generic",
        "template",
        "body",
        "script",
        "keywords",
    ],
)
def test_abstain_instead_of_guessing(html: str | None) -> None:
    assert homepage_evidence(html, HOST) is None


@pytest.mark.parametrize(
    ("title", "description"),
    [
        (
            "Play Football Games - Football Quizzes & Games",
            "Play free online football games and test your football trivia knowledge.",
        ),
        ("Play Soccer Games in Your Browser", "Try our arcade and play online soccer games"),
        ("Play Online Tennis Games", "Choose a court and play free tennis games"),
    ],
)
def test_playable_sports_not_generic_games(title: str, description: str) -> None:
    html = f'<title>{title}</title><meta name="description" content="{description}">'
    result = homepage_evidence(html, HOST)
    assert result and result["status"] == "corroborated"
    assert (result["function"], result["topic"]) == ("games", "sports")


@pytest.mark.parametrize(
    "headline",
    [
        "All-in-one CRM &amp; marketing automation for small business",
        "CRM and marketing automation suite",
        "CRM + marketing automation software",
    ],
)
def test_business_software_title_needs_separate_product_evidence(headline: str) -> None:
    title = f"<title>{headline}</title>"
    suggestion = homepage_evidence(title, HOST)
    assert suggestion and suggestion["status"] == "hint"
    app = script({"@context": SCHEMA, "@type": "WebApplication", "url": ROOT})
    result = homepage_evidence(title + app, HOST)
    assert result and result["status"] == "corroborated"
    assert (result["function"], result["topic"]) == ("software", "business")


@pytest.mark.parametrize(
    "title",
    [
        "Who will play football games this weekend?",
        "Watch athletes play football games online",
        "Reviews: Play online basketball games with friends",
        "Online football games and live results",
        "Play online soccer games: odds and scores",
        "CRM and marketing automation consulting",
        "Compare CRM and marketing automation suites",
        "Marketing automation platform reviews",
    ],
)
def test_reports_reviews_and_consulting_are_not_product_evidence(title: str) -> None:
    assert homepage_evidence(f"<title>{title}</title>", HOST) is None


def test_sports_news_remains_editorial_when_description_mentions_playing() -> None:
    html = (
        "<title>Sports news and highlights</title>"
        '<meta name="description" content="Teams play football games. Online sports news.">'
    )
    result = homepage_evidence(html, HOST)
    assert result and result["function"] == "publisher" and result["topic"] == "sports"
