import httpx
import pytest

from web_openness.config import ScanConfig
from web_openness.pipeline import Scanner
from web_openness.probes import HomepageProbe, RobotsProbe
from web_openness.probes.robots import parse_robots


@pytest.mark.parametrize(
    ("charset", "body"),
    [
        ("utf-16", b"User-agent: *\nAllow: /"),
        ("hex", b"User-agent: *\nAllow: /"),
        ("invalid", b"User-agent: *\nAllow: /"),
        ("utf-8", b"User-agent: *\nDisallow: \xff/"),
        ("utf-8", b"User-agent: *\nDisallow: \xef\xbf\xbd/"),
        ("utf-8", b"User-agent: # no product\nDisallow: /"),
        ("utf-8", b"Disallow: /"),
        ("utf-8", b"Allow: /"),
        ("utf-8", b"Crawl-delay: 600\nSitemap: https://example.org/index.xml"),
    ],
)
async def test_uninterpretable_rules_do_not_grant_permission(charset: str, body: bytes) -> None:
    calls = []

    def serve(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        return httpx.Response(
            200, headers={"content-type": f"text/plain; charset={charset}"}, content=body
        )

    snapshot = await Scanner(
        ScanConfig(request_delay_seconds=0),
        probes=(RobotsProbe(), HomepageProbe()),
        transport=httpx.MockTransport(serve),
    ).scan("example.org")
    assert calls == ["/robots.txt"]
    assert snapshot.observations["crawler.homepage_policy_allowed"].value is None
    assert snapshot.observations["human.homepage_status"].outcome.value == "skipped"


def test_parse_robots_extracts_agents_delays_and_sitemaps() -> None:
    parsed = parse_robots(
        """
        User-agent: *
        Crawl-delay: 2
        Allow: /

        User-agent: GPTBot
        User-agent: Google-Extended
        Disallow: /

        Sitemap: https://example.org/sitemap.xml
        """
    )

    assert parsed.user_agents == ("*", "google-extended", "gptbot")
    assert parsed.ai_user_agents == ("google-extended", "gptbot")
    assert parsed.crawl_delays == {"*": "2"}
    assert parsed.sitemaps == ("https://example.org/sitemap.xml",)


def test_parse_robots_uses_longest_matching_rule() -> None:
    parsed = parse_robots(
        """
        User-agent: *
        Disallow: /private/

        User-agent: WebOpennessBot
        Allow: /private/public$
        Disallow: /private/
        """
    )

    assert parsed.policy.can_fetch("https://example.org/private/public", "WebOpennessBot/0.1")
    assert not parsed.policy.can_fetch(
        "https://example.org/private/elsewhere", "WebOpennessBot/0.1"
    )


def test_parse_robots_preserves_declared_agent_for_evidence() -> None:
    parsed = parse_robots("User-agent: Example*Bot\nDisallow: /")

    assert parsed.user_agents == ("example*bot",)


def test_interleaved_sitemap_cannot_drop_a_shared_delay() -> None:
    parsed = parse_robots(
        "User-agent: *\nSitemap: https://example.org/map.xml\n"
        "User-agent: GPTBot\nCrawl-delay: 60\nDisallow: /secret"
    )
    assert parsed.sitemaps == ("https://example.org/map.xml",)
    assert parsed.extensions.crawl_delay("OtherBot") == 60
    assert parsed.crawl_delays == {"*": "60", "gptbot": "60"}
    assert not parsed.policy.can_fetch("https://example.org/secret", "OtherBot")


def test_redundant_wildcards_do_not_inflate_specificity() -> None:
    policy = parse_robots(
        "User-agent: *\nDisallow: /x\nAllow: /***\n"
        "Disallow: /private\nAllow: /*******te\nAllow: /private/free"
    ).policy
    assert not policy.can_fetch("https://example.org/x", "GPTBot")
    assert not policy.can_fetch("https://example.org/private", "GPTBot")
    assert policy.can_fetch("https://example.org/private/free", "GPTBot")


@pytest.mark.parametrize(
    "rules",
    [
        # A substring of our product name must not override the wildcard.
        "User-agent: *\nDisallow: /\nUser-agent: bot\nAllow: /",
        "User-agent: *\nDisallow: /\nUser-agent: Openness\nAllow: /",
        "User-agent: *\nDisallow: /\nUser-agent: Web*OpennessObservatory\n"
        "User-agent: GPT*Bot\nAllow: /",
        # Allowing a file is not permission to fetch an unlisted directory.
        "User-agent: *\nDisallow: /\nAllow: /index.html",
        "User-agent: *\nDisallow: /\nAllow: ***",
        "User-agent: *\nDisallow: ***",
        # Extensions cannot detach the first name from the following path rules.
        "User-agent: *\nSitemap: https://example.org/map.xml\nUser-agent: GPTBot\nDisallow: /",
        "User-agent: *\nContent-Signal: search=yes\nUser-agent: GPTBot\nDisallow: /",
        "User-agent: *\nCrawl-delay: 0\nUser-agent: GPTBot\nDisallow: /",
    ],
)
async def test_false_exceptions_must_not_authorize_a_visit(rules: str) -> None:
    requests = []

    def serve(request: httpx.Request) -> httpx.Response:
        requests.append(request.url.path)
        return httpx.Response(200, text=rules)

    snapshot = await Scanner(
        ScanConfig(request_delay_seconds=0),
        probes=(RobotsProbe(), HomepageProbe()),
        transport=httpx.MockTransport(serve),
    ).scan("example.org")
    obs = snapshot.observations
    assert requests == ["/robots.txt"]
    assert obs["crawler.homepage_policy_allowed"].value is False
    assert obs["crawler.ai_homepage_policies"].value["gptbot"] is False
    assert obs["crawler.declared_path_policies"].value["unmatched"]["allowed"] is False
    assert obs["human.homepage_status"].outcome.value == "skipped"


def test_specific_token_beats_wildcard_but_not_by_substring() -> None:
    parsed = parse_robots(
        "User-agent: *\nAllow: /\nCrawl-delay: 3\n"
        "User-agent: Bot\nDisallow: /\nCrawl-delay: 8\n"
        "User-agent: X\nDisallow: /\n"
        "User-agent: GPTBot\nDisallow: /story\n"
        "User-agent: GPTBOT\nAllow: /story/open$"
    )
    root = "https://example.org/"
    assert not parsed.policy.can_fetch(root, "x")
    assert not parsed.policy.can_fetch(root, "bot")
    assert parsed.policy.can_fetch(root, "ClaudeBot")
    assert parsed.extensions.crawl_delay("ClaudeBot") == 3
    assert not parsed.policy.can_fetch(root + "story", "gptbot")
    assert parsed.policy.can_fetch(root + "story/open", "GPTBot")


def test_directory_and_index_are_separate_even_with_a_named_exception() -> None:
    parsed = parse_robots(
        "User-agent: *\nDisallow: /\nAllow: /index.html\n"
        "User-agent: GPTBot\nDisallow: /\nAllow: /$\n"
        "User-agent: X\nDisallow: /folder/\nAllow: /folder/index.html"
    )
    root = "https://example.org/"
    assert not parsed.policy.can_fetch(root, "*")
    assert parsed.policy.can_fetch(root + "index.html", "*")
    assert parsed.policy.can_fetch(root, "GPTBot")
    assert not parsed.policy.can_fetch(root + "index.html", "gptbot")
    assert not parsed.policy.can_fetch(root + "folder/", "x")
    assert parsed.policy.can_fetch(root + "folder/index.html", "x")


@pytest.mark.parametrize(
    ("pattern", "denied", "allowed"),
    [
        ("/*?download=1$", "/story?download=1", "/story?download=10"),
        ("/?q=%E4%BA%AC%E9%83%BD$", "/?q=京都", "/?q=Kyoto"),
        ("/story?$", "/story?", "/story#?"),
        ("/work?view=%70rint$", "/work?view=print", "/work?view=print&lang=en"),
        ("/edition=1$", "/edition=1", "/edition=10"),
        ("/work;print$", "/work;print", "/work;print/"),
        ("/%E3%83%84", "/ツ", "/another"),
        ("/foo%2Fbar", "/foo%2fbar", "/foo/bar"),
        ("/item%2A$", "/item*", "/item-more"),
        ("/cost%24", "/cost$", "/cost"),
    ],
)
async def test_exact_path_rules_gate_requests_and_panel_results(
    pattern: str, denied: str, allowed: str
) -> None:
    rules = f"User-agent: *\nDisallow: {pattern}\nUser-agent: GPTBot\nAllow: /"
    calls = []

    def serve(request: httpx.Request) -> httpx.Response:
        calls.append(request.url)
        if request.url.path == "/robots.txt":
            return httpx.Response(200, text=rules)
        return httpx.Response(200, html="<p>Story</p>")

    scanner = Scanner(
        ScanConfig(page_mode=True, request_delay_seconds=0),
        probes=(RobotsProbe(), HomepageProbe()),
        transport=httpx.MockTransport(serve),
    )
    for path, permitted in ((denied, False), (allowed, True)):
        result = await scanner.scan("https://example.org" + path)
        assert not result.errors
        declared = result.observations["crawler.declared_path_policies"].value
        assert declared["tokens"] == {"*": permitted, "gptbot": True}
        assert declared["unmatched"] == {"basis": "wildcard", "allowed": permitted}
        panel = result.observations["crawler.purpose_policies"].value
        assert panel["ai_training"]["disallowed"] == ([] if permitted else ["claudebot"])
    assert [str(u) for u in calls] == [
        "https://example.org/robots.txt",
        "https://example.org/robots.txt",
        "https://example.org" + allowed.partition("#")[0],
    ]


async def test_redirect_policy_checks_the_normalized_request_not_the_location_text() -> None:
    calls = []

    def serve(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        if request.url.path == "/robots.txt":
            return httpx.Response(200, text="User-agent: *\nDisallow: /private$")
        return httpx.Response(302, headers={"Location": "https://example.org/new/../private#x"})

    result = await Scanner(
        ScanConfig(request_delay_seconds=0),
        probes=(RobotsProbe(), HomepageProbe()),
        transport=httpx.MockTransport(serve),
    ).scan("example.org")
    assert calls == ["/robots.txt", "/"]
    assert "RequestPolicyDenied" in result.errors[0].message
