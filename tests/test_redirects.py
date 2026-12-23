"""Exercise raw redirect headers; no URL is visited."""

import pytest

from web_openness.redirects import recovery_url, redirect_reason

ROOT = "https://example.org/"
RULES = ROOT + "robots.txt"


@pytest.mark.parametrize(
    ("locations", "reason"),
    [
        ([], "missing_location"),
        (["/en", "/fr"], "multiple_locations"),
        (["https://other.example.org/"], "other_subdomain"),
        (["http://www.example.org/"], "non_https"),
        (["https://www.example.org.evil.org/"], "different_site"),
        (["https://elsewhere.org:443/en"], "different_site"),
        (["https://example.org:8443/"], "noncanonical_authority"),
        (["https://user:secret@example.org/"], "noncanonical_authority"),
        (["/en?tracking=private"], "query_or_fragment"),
        (["/"], "self_redirect"),
        (["/sign-in"], "account_path"),
        (["/log-in?return=secret"], "account_path"),
        (["/captcha/?next=private"], "verification_path"),
        (["/home?redirect=/login"], "query_or_fragment"),
        (["/article"], "unapproved_path_or_form"),
        (["/a\n/b"], "invalid_location"),
    ],
)
def test_redirect_diagnostics_never_include_header_values(
    locations: list[str], reason: str
) -> None:
    assert redirect_reason(ROOT, locations) == reason


def test_account_moved_from_rules_is_still_an_account() -> None:
    assert redirect_reason(RULES, ["/login"]) == "account_path"
    assert redirect_reason(RULES, ["/policy"]) == "alternate_rules_path"
    assert redirect_reason(RULES, ["sso/login"]) == "account_path"
    assert redirect_reason(RULES, ["/verify/"]) == "verification_path"
    assert redirect_reason(ROOT + "assets/robots.txt", ["/shop/"]) == "rules_to_page"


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
    "path",
    [
        "/home",
        "/index.html",
        "/en/",
        "/de",
        "/es-MX/",
        "/pt_BR/index.htm",
        "/zh-CN/home/",
        "/us/en/",
        "/intl/de/home",
        "/ie/en/index.aspx",
        "/index.php",
    ],
)
def test_limited_home_variants_do_not_change_rules_permissions(path: str) -> None:
    assert recovery_url(ROOT, path) == ROOT[:-1] + path
    assert recovery_url(ROOT, "HTTPS://WWW.EXAMPLE.ORG" + path) == "https://www.example.org" + path
    assert recovery_url(RULES, path) is None
    assert recovery_url(RULES, "https://www.example.org" + path) is None


def test_only_approved_landings_root_and_exact_robots_can_redirect() -> None:
    assert recovery_url(ROOT, "https://WWW.EXAMPLE.ORG") == "https://www.example.org/"
    assert recovery_url(ROOT, "https://www.example.org:443/") == "https://www.example.org/"
    assert recovery_url(RULES, "https://www.example.org:443/robots.txt") == (
        "https://www.example.org/robots.txt"
    )
    assert recovery_url("https://example.org", "/") is None
    assert recovery_url(ROOT, "/robots.txt") is None
    assert recovery_url(RULES, "https://www.example.org/Robots.txt") is None
    assert recovery_url(RULES, "https://www.example.org/robots.txt/") is None
    assert recovery_url(ROOT + "en", "/de") == ROOT + "de"
    assert recovery_url(ROOT + "login", "/de") is None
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
        "https://www.example.org:0443/",
        "https://www.example.org:443@evil.org/",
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


def test_expansion_is_opt_in_and_preserves_origin_and_resource_type() -> None:
    for location, path in [
        ("us/", "us/"),
        ("//www.example.org/shop/#tab", "shop/"),
        ("/en/us/", "en/us/"),
        ("/web", "web"),
        ("default.aspx", "default.aspx"),
    ]:
        host = "www.example.org" if location.startswith("//") else "example.org"
        assert recovery_url(ROOT, location) is None
        assert recovery_url(ROOT, location, expanded=True) == "https://" + host + "/" + path
        assert recovery_url(RULES, location, expanded=True) is None
    for bad in ("login", "/en/login", "/web?token=A", "/../../web", "//bad.org/", "/go", "/ad"):
        assert recovery_url(ROOT, bad, expanded=True) is None
    for path in ("/robots.txt/", "/assets/robots.txt", "/robots", "/robots-en.txt"):
        assert recovery_url(RULES, path, expanded=True) == ROOT + path[1:]
        assert recovery_url(ROOT, path, expanded=True) is None
        assert recovery_url(RULES, "https://www.example.org" + path, expanded=True) is None


@pytest.mark.parametrize(
    "path",
    [
        "/zh-Hant-TW/",
        "/global/en_US/",
        "/es-419/index.shtml",
        "/ca/fr-CA/home.jsp",
        "/international/sr-Latn/",
        "/en-US/en/",
    ],
)
def test_localized_homes_are_not_policy_files(path: str) -> None:
    assert recovery_url(ROOT, path, expanded=True) == ROOT[:-1] + path
    assert recovery_url(RULES, path, expanded=True) is None


@pytest.mark.parametrize("path", ["/de/startseite", "/fr/accueil/", "/en-US.html", "/index.cfm"])
def test_public_landing_extensions_are_opt_in(path: str) -> None:
    assert recovery_url(ROOT, path) is None
    assert recovery_url(ROOT, path, expanded=True) == ROOT[:-1] + path
    assert recovery_url(RULES, path, expanded=True) is None
    for extra in ("/login", "?session=x", "/../account"):
        assert recovery_url(ROOT, path + extra, expanded=True) is None


@pytest.mark.parametrize(
    "path",
    [
        "/content/static/robots.txt",
        "/robots.php",
        "/.well-known/robots.txt",
        "/seo/robots-prod.txt",
        "/cdn/robots.default.txt",
        "/metadata/robots.fr.txt",
    ],
)
def test_only_same_origin_policy_aliases(path: str) -> None:
    assert recovery_url(RULES, path, expanded=True) == ROOT[:-1] + path
    assert recovery_url(RULES, "https://www.example.org" + path, expanded=True) is None
    assert recovery_url(ROOT, path, expanded=True) is None


@pytest.mark.parametrize(
    "path",
    [
        "/auth/robots.txt",
        "/verify/robots.txt",
        "/assets/../robots.txt",
        "/.well-known/robots.txt?token=foo",
        "/files/profile/robots.txt",
        "/global/en-US/sign-in",
        "/ca/fr-CA/payment",
        "/zh-Hant-TW/login",
        "/intl/verify/",
        "/static/robots.php/next",
        "/assets/robots.js",
        "/metadata/robots.jsx",
        "/cdn/robots.sso.txt",
    ],
)
def test_localization_does_not_open_other_routes(path: str) -> None:
    assert recovery_url(ROOT, path, expanded=True) is None
    assert recovery_url(RULES, path, expanded=True) is None


def test_current_directory_resolves_against_the_request_not_always_the_root() -> None:
    assert recovery_url(ROOT, "./en/") is None
    assert recovery_url(ROOT, "./en/#tab?state", expanded=True) == ROOT + "en/"
    assert recovery_url(ROOT + "en/", "./index.html", expanded=True) == ROOT + "en/index.html"
    assert recovery_url(ROOT + "en", "./index.html", expanded=True) == ROOT + "index.html"
    assert recovery_url(RULES, ".well-known/robots.txt", expanded=True) == (
        ROOT + ".well-known/robots.txt"
    )
    assert recovery_url(ROOT + "seo/robots.txt", "./robots-prod.txt", expanded=True) == (
        ROOT + "seo/robots-prod.txt"
    )
    for path in ("./robots.txt", ".well-known/robots.txt", "./.well-known/robots.txt"):
        assert recovery_url(ROOT, path, expanded=True) is None
    for path in ("./en/", "./en/?secret#tab", "./login", "./../en/", ".//www.example.org/"):
        assert recovery_url(RULES, path, expanded=True) is None
        if path != "./en/":
            assert recovery_url(ROOT, path, expanded=True) is None


@pytest.mark.parametrize("query", ["lang=en", "locale=fr-CA", "hl=zh_Hant_TW", "language=es-419"])
def test_one_language_selector_is_preserved_exactly(query: str) -> None:
    for source in (ROOT, RULES):
        location = "?" + query
        assert recovery_url(source, location) is None
        assert recovery_url(source, location + "#private", expanded=True) == source + location
        assert recovery_url(source + location, location, expanded=True) is None
    assert recovery_url(ROOT, "/en?" + query, expanded=True) == ROOT + "en?" + query
    assert (
        recovery_url(ROOT + "fr/?lang=en", "./index.html", expanded=True) == ROOT + "fr/index.html"
    )
    assert recovery_url(RULES, "https://www.example.org/robots.txt?" + query, expanded=True) is None


@pytest.mark.parametrize(
    "query",
    [
        "redirect=https://example.org",
        "lang=private",
        "lang=en&session=id",
        "lang=en&lang=es",
        "lang=en;foo",
        "lang=%65n",
        "locale=es-419/other",
        "locale=en?",
        "user=en",
        "lang=",
        "",
    ],
)
def test_never_strip_queries_to_manufacture_an_approved_target(query: str) -> None:
    for source in (ROOT, RULES):
        assert recovery_url(source, "?" + query, expanded=True) is None
        assert recovery_url(source, source + "?" + query, expanded=True) is None
        assert recovery_url(source + "?" + query, "?" + "lang=en", expanded=True) is None
    assert recovery_url(ROOT, "/login?lang=en", expanded=True) is None
    assert recovery_url(ROOT, "https://elsewhere.org/?lang=en", expanded=True) is None
