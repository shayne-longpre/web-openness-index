"""Public root redirects are observations, not permissions or ownership proofs."""

import pytest

from web_openness.redirects import recovery_url
from web_openness.site_identity import external_host, relationship

ROOT = "https://a.org/"


@pytest.mark.parametrize(
    ("source", "destination", "expected"),
    [
        (ROOT, "https://WWW.B.co.uk", "www.b.co.uk"),
        (ROOT, "//b.org:443/", "b.org"),
        (ROOT + "robots.txt", "//b.org/robots.txt", "b.org"),
        (ROOT + "robots.txt", "//b.org/", None),
        (ROOT, "//b.org/robots.txt", None),
        (ROOT + "en", "//b.org/", None),
        (ROOT, "https://b.org/auth", None),
        (ROOT, "https://b.org/?id=secret", None),
        (ROOT, "https://b.org/#secret", None),
        (ROOT, "https://b.org:444/", None),
        (ROOT, "https://b.org./", None),
        (ROOT, "https://secret@b.org/", None),
        (ROOT, "https://b.org/\n", None),
        (ROOT, "https://secret.b.org/", None),
        (ROOT, "https://account.github.io/", None),
        (ROOT, "https://127.0.0.1/", None),
        (ROOT, "https://xn--a.org/", None),
        (ROOT, "https://www.a.org/", None),
        (ROOT, "http://b.org/", None),
    ],
)
def test_redacted_host(source: str, destination: str, expected: str | None) -> None:
    assert external_host(source, destination) == expected
    if expected:
        assert recovery_url(source, destination, expanded=True) is None


@pytest.mark.parametrize(
    ("stage", "status", "target", "prior", "items", "expected"),
    [
        ("rules", 301, "b.org", {"b.org"}, {"Q1"}, "policy_route"),
        ("page", 302, "b.org", {"b.org"}, {"Q1"}, "temporary_route"),
        ("page", 303, "b.org", {"b.org"}, {"Q1"}, "temporary_route"),
        ("page", 307, "b.org", {"b.org"}, {"Q1"}, "temporary_route"),
        ("page", 301, None, {"b.org"}, {"Q1"}, "permanent_route"),
        ("page", 301, "b.org", set(), {"Q1"}, "permanent_route"),
        ("page", 301, "b.org", {"b.org"}, set(), "permanent_route"),
        ("page", 301, "b.org", {"b.org", "c.org"}, {"Q1"}, "conflicting_routes"),
        ("page", 301, "b.org", {"b.org"}, {"Q2"}, "ambiguous_identity"),
        ("page", 301, "b.org", {"b.org"}, {"Q1", "Q2"}, "ambiguous_identity"),
        ("page", 308, "b.org", {"b.org"}, {"Q1"}, "migration_candidate"),
    ],
)
def test_only_independently_corroborated_homepage_moves_are_candidates(
    stage: str, status: int, target: str | None, prior: set[str], items: set[str], expected: str
) -> None:
    assert (
        relationship(
            "a.org",
            target,
            stage=stage,
            status=status,
            previous=prior,
            official={"a.org": {"Q1"}, "b.org": items},
        )
        == expected
    )
