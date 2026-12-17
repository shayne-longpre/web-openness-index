import httpx
import pytest

from web_openness.config import ScanConfig
from web_openness.pipeline import Scanner
from web_openness.probes import HomepageProbe, RobotsProbe
from web_openness.probes.robots import parse_robots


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
