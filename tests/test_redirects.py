"""Exercise raw redirect headers; no URL is visited."""

import pytest

from web_openness.redirects import recovery_url

ROOT = "https://example.org/"
RULES = ROOT + "robots.txt"


@pytest.mark.parametrize(
    "domain", ["example.org", "example.co.uk", "a.github.io", "xn--bcher-kva.de"]
)
def test_only_corresponding_apex_and_www(domain: str) -> None:
    for path in ("/", "/robots.txt"):
        apex = "https://" + domain + path
        other = "https://www." + domain + path
        assert recovery_url(apex, other) == other
        assert recovery_url(other, apex) == apex
        assert recovery_url(apex, apex) is None
        assert recovery_url(apex, path) is None
        assert recovery_url(apex, "https://other." + domain + path) is None


@pytest.mark.parametrize(
    "path", ["/home", "/index.html", "/en/", "/de", "/es-MX/", "/pt_BR/index.htm", "/zh-CN/home/"]
)
def test_limited_home_variants_do_not_change_rules_permissions(path: str) -> None:
    assert recovery_url(ROOT, path) == ROOT[:-1] + path
    assert recovery_url(ROOT, "HTTPS://WWW.EXAMPLE.ORG" + path) == "https://www.example.org" + path
    assert recovery_url(RULES, path) is None
    assert recovery_url(RULES, "https://www.example.org" + path) is None


def test_only_source_root_and_exact_robots_can_redirect() -> None:
    assert recovery_url(ROOT, "https://WWW.EXAMPLE.ORG") == "https://www.example.org/"
    assert recovery_url("https://example.org", "/") is None
    assert recovery_url(ROOT, "/robots.txt") is None
    assert recovery_url(RULES, "https://www.example.org/Robots.txt") is None
    assert recovery_url(RULES, "https://www.example.org/robots.txt/") is None
    assert recovery_url(ROOT + "en", "/de") is None
    assert recovery_url("https://a.github.io/", "https://b.github.io/") is None
    assert recovery_url("https://www.example.org/", "https://www.www.example.org/") is None


@pytest.mark.parametrize(
    "bad",
    [
        None,
        "",
        " ",
        "http://www.example.org",
        "//www.example.org",
        "///www.example.org",
        "/go",
        "/ad",
        "/login",
        "/home/login",
        "/en/signup",
        "/en//",
        "/robots.txt;foo",
        "/../en",
        "/a/../en/",
        "/%65n",
        "/en?",
        "/en?track=1",
        "/en#",
        "/en#s",
        "/en\n",
        "\t/en",
        "/e\x00n",
        " /en",
        r"/\evil.org",
        "https://www.example.org:443/",
        "https://www.example.org:/",
        "https://www.example.org./",
        "https://www.example.org#",
        "https://www.example.org?",
        "https://www.example.org@evil.org/",
        "https://user:pass@www.example.org/",
        "https://@www.example.org/",
        "https://www.example.org.evil.org/",
        "https://www.exa\tmple.org/",
        "https://www.example.org/en, /home",
        "https://www.example.org:8443/",
        "https://www.exámple.org/",
        "https://www.example.org/en/EU/",
    ],
)
def test_ambiguous_routes_and_foreign_origins_fail_closed(bad: str | None) -> None:
    assert recovery_url(ROOT, bad) is None
    assert recovery_url(RULES, bad) is None


@pytest.mark.parametrize(
    "host",
    [
        "localhost",
        "127.0.0.1",
        "com",
        "co.uk",
        "github.io",
        "pages.dev",
        "a.b.example.org",
        "xn--invalid-punycode-1.com",
        "www.example.org.",
        "a@www.example.org",
        "example.org:443",
    ],
)
def test_source_also_requires_one_canonical_registrant(host: str) -> None:
    assert recovery_url(f"https://{host}/", "/en") is None
    assert recovery_url(f"https://{host}/robots.txt", f"https://www.{host}/robots.txt") is None
