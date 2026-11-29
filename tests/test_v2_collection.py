import csv
import json
from pathlib import Path
from unittest.mock import AsyncMock

import httpx
import pytest

from web_openness.analysis import export_analysis
from web_openness.bots import AI_AGENTS, CATALOG, category, parse_cloudflare_reference
from web_openness.config import ScanConfig
from web_openness.models import ObservationOutcome
from web_openness.pipeline import Scanner
from web_openness.privacy import public_value
from web_openness.probes import HomepageProbe, MetadataProbe, PageSignalsProbe, RobotsProbe
from web_openness.probes import dns_metadata as dns_probe
from web_openness.probes.provider_signals import _cdn_hints
from web_openness.runner import RunStore
from web_openness.signals import PROBE_SIGNALS, SIGNAL_KEYS


def test_bot_reference_preserves_unknowns_and_distinguishes_categories() -> None:
    assert len(CATALOG.tokens) == 21
    assert category("ClaudeBot") == "ai_crawler"
    assert category("Claude-User") == "ai_assistant"
    assert category("OAI-SearchBot") == "ai_search"
    assert category("Googlebot") == "search_engine"
    assert category("Google-Extended") == "policy_token"
    assert category("NewBot") == "unknown"
    assert category("*") == "wildcard"
    assert "googlebot" not in AI_AGENTS
    assert all(source.get("license") and source.get("revision") for source in CATALOG.sources)


def test_catalog_update_parser_reads_categories_and_rejects_schema_changes() -> None:
    row = "| TestBot | Example | AI Crawler | `123` | `TestBot` |"
    assert parse_cloudflare_reference(row) == {"testbot": "ai_crawler"}
    for invalid in ("not a bot table", row.replace("AI Crawler", "New Category"), row + "\n" + row):
        with pytest.raises(ValueError):
            parse_cloudflare_reference(invalid)


@pytest.mark.asyncio
async def test_page_target_uses_path_policy_and_preserves_all_declared_agents() -> None:
    requests = []

    def respond(request: httpx.Request) -> httpx.Response:
        requests.append(str(request.url))
        if request.url.path == "/robots.txt":
            return httpx.Response(
                200,
                text="""User-agent: *
Disallow: /
Allow: /free
User-agent: ClaudeBot
Disallow: /free
User-agent: NewBot
Allow: /
""",
            )
        return httpx.Response(
            200, headers={"content-type": "text/html"}, text="<title>Free</title>"
        )

    scanner = Scanner(
        ScanConfig(page_mode=True, request_delay_seconds=0),
        probes=[RobotsProbe(), HomepageProbe(), MetadataProbe()],
        transport=httpx.MockTransport(respond),
    )
    snapshot = await scanner.scan("https://example.org/free?lang=en#section")
    assert requests == ["https://example.org/robots.txt", "https://example.org/free?lang=en"]
    assert snapshot.target_url == "https://example.org/free?lang=en"
    assert snapshot.observations["crawler.homepage_policy_allowed"].value is False
    assert snapshot.observations["crawler.declared_path_policies"].value["tokens"] == {
        "*": True,
        "claudebot": False,
        "newbot": True,
    }
    assert snapshot.observations["crawler.bot_categories"].value["tokens"]["newbot"] == "unknown"
    assert snapshot.observations["metadata.html_title"].value == "Free"


@pytest.mark.asyncio
@pytest.mark.parametrize("free", [True, False])
async def test_page_access_declarations_are_not_confused_with_wall_markers(free: bool) -> None:
    def respond(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            return httpx.Response(404)
        return httpx.Response(
            200,
            headers={"content-type": "text/html"},
            text=(
                '<script type="application/ld+json">'
                + json.dumps(
                    {
                        "@type": "NewsArticle",
                        "isAccessibleForFree": free,
                        "requiresSubscription": not free,
                    }
                )
                + '</script><div class="cookie-banner">Cookies</div>'
            ),
        )

    snapshot = await Scanner(
        ScanConfig(page_mode=True, request_delay_seconds=0),
        probes=[RobotsProbe(), HomepageProbe(), PageSignalsProbe()],
        transport=httpx.MockTransport(respond),
    ).scan("https://example.org/article")
    value = snapshot.observations["economic.subscription_required"].value
    assert value is not None
    assert snapshot.observations["human.paywall_detected"].outcome == (
        ObservationOutcome.NO_EVIDENCE if free else ObservationOutcome.OBSERVED
    )
    assert (
        snapshot.observations["human.cookie_wall_detected"].outcome == ObservationOutcome.OBSERVED
    )
    assert value is (not free)


@pytest.mark.asyncio
async def test_probe_failure_fills_owned_fields_without_hiding_later_results() -> None:
    class BrokenMetadata:
        name = "homepage_metadata"

        async def collect(self, _context: object) -> dict[str, object]:
            raise RuntimeError("broken parser")

    snapshot = await Scanner(
        ScanConfig(request_delay_seconds=0),
        probes=[BrokenMetadata()],  # type: ignore[list-item]
        transport=httpx.MockTransport(lambda _: httpx.Response(200)),
    ).scan("example.org")
    assert all(
        snapshot.observations[key].outcome == ObservationOutcome.ERROR
        for key in PROBE_SIGNALS["homepage_metadata"]
    )
    assert "broken parser" in snapshot.observations["metadata.feeds"].method


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "answers,error",
    [
        (["alias.example.org", "site.fastly.net", None], None),
        (["alias.example.org", "example.org"], "CNAME loop"),
        (["a.example.org", "b.example.org", "c.example.org", "d.example.org"], "hop limit"),
    ],
)
async def test_cname_chain_is_bounded_and_keeps_intermediate_names(
    monkeypatch: pytest.MonkeyPatch,
    answers: list[str | None],
    error: str | None,
) -> None:
    query = AsyncMock(
        side_effect=[dns_probe._DNSLookup(values=(name,) if name else ()) for name in answers]
    )
    monkeypatch.setattr(dns_probe, "_query", query)
    chain, reason = await dns_probe._cname_chain(object(), "example.org", 1)  # type: ignore[arg-type]
    assert len(chain) <= 4
    assert query.await_count <= 4
    if error:
        assert reason is not None and error in reason
    else:
        assert chain == ("alias.example.org", "site.fastly.net")
        assert reason is None
        assert dns_probe._provider_hints(chain, dns_probe.EDGE_PROVIDER_SUFFIXES) == ["fastly"]


@pytest.mark.parametrize(
    "headers,expected",
    [
        ({"cf-ray": "123-SFO"}, ["cloudflare"]),
        ({"cf-cache-status": "HIT"}, ["cloudflare"]),
        ({"akamai-grn": "123"}, ["akamai"]),
        ({"x-akamai-transformed": "9"}, ["akamai"]),
        ({"fastly-debug-digest": "123"}, ["fastly"]),
        ({"via": "1.1 fastly", "x-served-by": "cache-a"}, []),
        ({"via": "1.1 varnish", "x-served-by": "cache-jfk1041-JFK, cache-ord1720-ORD"}, ["fastly"]),
        # Verbatim November 28 MDN page headers (no body, cookie values, or request IDs).
        (
            {
                "via": "1.1 google, 1.1 varnish, 1.1 varnish, 1.1 varnish",
                "x-served-by": "cache-bfi-kbfi7400023-BFI, cache-bfi-kbfi7400023-BFI, "
                "cache-bfi-kbfi7400061-BFI, cache-bur-kbur8200064-BUR",
            },
            ["fastly"],
        ),
        ({"via": "1.1 varnish", "x-served-by": "cache-jfk1041-JFK, marketing-site"}, []),
        ({"via": "1.1 varnish", "x-served-by": "cache-jfk1041-ORD"}, []),
        ({"via": "1.1 not-varnish", "x-served-by": "cache-jfk1041-JFK"}, []),
        ({"x-served-by": "cache-jfk1041-JFK"}, []),
        ({"x-served-by": "cache-a", "x-cache": "HIT"}, []),
        ({"server": "not-cloudflare-or-akamai"}, []),
    ],
)
def test_provider_headers_do_not_promote_generic_cache_markers(
    headers: dict[str, str],
    expected: list[str],
) -> None:
    assert _cdn_hints(headers) == expected


def test_public_values_remove_url_secrets_without_modifying_input() -> None:
    value = {
        "url": "https://name:password@example.org/path?token=SECRET#PRIVATE",
        "nested": ["failed at https://example.org/a?q=SECOND"],
        "https://example.org/?key=THIRD": True,
    }
    result = public_value(value)
    rendered = json.dumps(result)
    assert not any(
        secret in rendered for secret in ("password", "SECRET", "PRIVATE", "SECOND", "THIRD")
    )
    assert result["url"] == "https://example.org/path"
    assert "SECRET" in str(value)
    assert public_value("Go to /login?token=SECRET#fragment") == "Go to /login"


def test_public_url_key_collisions_fail_instead_of_losing_data() -> None:
    with pytest.raises(ValueError, match="collapse"):
        public_value({"https://example.org/?a=1": True, "https://example.org/?a=2": False})


def test_failed_and_ceased_jobs_stay_in_export_denominator(tmp_path: Path) -> None:
    state = tmp_path / "runner.sqlite3"
    with RunStore(state) as store:
        run_id = store.create_run(["example.org", "example.net"])
        with store.connection:
            store.connection.execute(
                "UPDATE jobs SET status = 'failed', error = ?",
                ("failed at https://example.org/?token=SECRET",),
            )
            store.connection.execute("UPDATE jobs SET status = 'ceased' WHERE ordinal = 1")
    exported = export_analysis(
        tmp_path / "empty",
        tmp_path / "public",
        state_path=state,
        batch_run_id=run_id,
    )
    summary = json.loads(exported.summary_path.read_text())
    assert summary["job_count"] == summary["jobs_without_snapshot"] == 2
    assert summary["outcomes"] == {"not_recorded": 2 * len(SIGNAL_KEYS)}
    assert summary["job_statuses"] == {"failed": 1, "ceased": 1}
    assert exported.jobs_path is not None
    assert "SECRET" not in exported.jobs_path.read_text()
    with exported.observations_path.open() as handle:
        assert len(list(csv.DictReader(handle))) == 2 * len(SIGNAL_KEYS)


def test_page_jobs_remain_separate_without_parallelizing_the_host(tmp_path: Path) -> None:
    with RunStore(tmp_path / "runner.sqlite3") as store:
        run_id = store.create_run(
            ["https://example.org/a", "https://example.org/b"], page_mode=True
        )
        rows = store.connection.execute(
            "SELECT target, registrable_domain FROM jobs WHERE run_id = ?", (run_id,)
        ).fetchall()
        assert [row["target"] for row in rows] == ["https://example.org/a", "https://example.org/b"]
        assert {row["registrable_domain"] for row in rows} == {"example.org"}
