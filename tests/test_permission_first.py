import hashlib

import pytest

from web_openness.probes.policy_signals import analyze_public_text

URL = "https://archive.example.org/policy"


@pytest.mark.parametrize(
    ("field", "text"),
    [
        ("scraping", "Without Example's prior written permission, do not scrape our pages."),
        ("ai", "Using our articles to train AI models is not permitted without a license."),
        (
            "ai",
            "Using Example's material to develop machine-learning systems "
            "is not allowed without consent.",
        ),
    ],
)
def test_direct_qualification_cites_original_sentence(field: str, text: str) -> None:
    declarations = getattr(analyze_public_text(text, URL), field)
    assert any(
        d.detail and d.sentence_sha256 == hashlib.sha256(text.encode()).hexdigest()
        for d in declarations
    )


@pytest.mark.parametrize(
    ("field", "text"),
    [
        ("ai", "Using our articles to train AI models is permitted without a license."),
        ("ai", "Using another's articles to train AI models is not permitted without a license."),
        (
            "ai",
            "The manual says: Using our articles to train AI models "
            "is not permitted without a license.",
        ),
        (
            "scraping",
            "Without our written permission, do not scrape third-party pages "
            "to create our website.",
        ),
        ("scraping", "Without their permission, do not scrape our pages."),
        ("scraping", "Permitted without a licence: (i) copying material; (ii) scraping the site."),
        (
            "ai",
            "Not allowed without written consent: (i) copy our articles except to train AI models; "
            "(ii) sell the site.",
        ),
        (
            "ai",
            "Not permitted without permission: (i) resell our articles. "
            "Elsewhere: (ii) train AI models on our articles.",
        ),
    ],
)
def test_grants_third_parties_and_exceptions_are_not_site_bans(field: str, text: str) -> None:
    assert not getattr(analyze_public_text(text, URL), field)


def test_each_item_needs_the_permission_heading_and_its_own_material() -> None:
    lead = "(b) Not permitted without our prior written licence:"
    first = "(i) scraping the site except as allowed above;"
    second = "(ii) training AI models on our articles."
    findings = analyze_public_text(f"{lead} {first} {second}", URL)
    for declarations, passage in [
        (findings.scraping, f"{lead} {first}"),
        (findings.ai, f"{lead}\n{second}"),
    ]:
        assert any(
            d.detail and d.passage_sha256 == hashlib.sha256(passage.encode()).hexdigest()
            for d in declarations
        )
    assert not analyze_public_text(second, URL).ai


def test_unrecognized_host_abstains_on_brand_name() -> None:
    text = "Using Example's articles to train AI models is not permitted without a license."
    assert not analyze_public_text(text, "https://localhost/policy").ai
