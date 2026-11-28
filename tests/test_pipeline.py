import asyncio
from pathlib import Path

import httpx
import pytest

from web_openness.config import ScanConfig
from web_openness.governance import CollectionCeased
from web_openness.models import Confidence, Observation, ObservationOutcome
from web_openness.pipeline import DomainScanTimedOut, Scanner, normalize_target
from web_openness.probes import (
    HomepageProbe,
    MetadataProbe,
    PageSignalsProbe,
    PreservationProbe,
    RobotsProbe,
    SitemapProbe,
    WellKnownProbe,
)
from web_openness.probes.base import ProbeContext
from web_openness.safety import URLSafetyError
from web_openness.storage import write_snapshot

OFFLINE_HTTP_PROBES = (
    RobotsProbe(),
    SitemapProbe(),
    HomepageProbe(),
    MetadataProbe(),
    PageSignalsProbe(),
    WellKnownProbe(),
)


def test_normalize_target() -> None:
    assert normalize_target("Example.ORG/path") == ("example.org", "https://example.org")
    assert normalize_target("http://example.org:8080") == (
        "example.org",
        "http://example.org:8080",
    )


@pytest.mark.asyncio
async def test_scanner_rejects_local_target_before_running_probes() -> None:
    class ExplodingProbe:
        name = "must_not_run"

        async def collect(self, _context: ProbeContext) -> dict[str, Observation]:
            raise AssertionError("probe ran before destination validation")

    def handler(request: httpx.Request) -> httpx.Response:
        raise AssertionError(f"HTTP request reached transport: {request.url}")

    scanner = Scanner(
        ScanConfig(request_delay_seconds=0),
        probes=(ExplodingProbe(),),
        transport=httpx.MockTransport(handler),
    )

    with pytest.raises(URLSafetyError):
        await scanner.scan("localhost")


@pytest.mark.asyncio
async def test_scanner_enforces_cease_list_before_network(tmp_path: Path) -> None:
    cease_list = tmp_path / "cease-list.txt"
    cease_list.write_text("example.org\n", encoding="utf-8")

    def handler(request: httpx.Request) -> httpx.Response:
        raise AssertionError(f"ceased target reached transport: {request.url}")

    scanner = Scanner(
        ScanConfig(request_delay_seconds=0, cease_list_path=cease_list),
        transport=httpx.MockTransport(handler),
    )

    with pytest.raises(CollectionCeased, match=r"example\.org"):
        await scanner.scan("news.example.org")


@pytest.mark.asyncio
async def test_scanner_reloads_cease_list_before_each_target(tmp_path: Path) -> None:
    cease_list = tmp_path / "cease-list.txt"
    cease_list.write_text("", encoding="utf-8")

    def handler(request: httpx.Request) -> httpx.Response:
        raise AssertionError(f"newly ceased target reached transport: {request.url}")

    scanner = Scanner(
        ScanConfig(request_delay_seconds=0, cease_list_path=cease_list),
        transport=httpx.MockTransport(handler),
    )
    cease_list.write_text("example.org\n", encoding="utf-8")

    with pytest.raises(CollectionCeased, match=r"example\.org"):
        await scanner.scan("example.org")


@pytest.mark.asyncio
async def test_scan_collects_evidence_without_live_network(tmp_path: Path) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            return httpx.Response(
                200,
                text=(
                    "User-agent: *\nAllow: /\n"
                    "User-agent: GPTBot\nDisallow: /\n"
                    "Sitemap: https://example.org/sitemap.xml\n"
                ),
                request=request,
            )
        if request.url.path == "/llms.txt":
            return httpx.Response(200, text="# Example", request=request)
        if request.url.path == "/sitemap.xml":
            return httpx.Response(
                200,
                text=(
                    '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
                    "<url><loc>https://example.org/one</loc></url>"
                    "</urlset>"
                ),
                request=request,
            )
        if request.url.path == "/":
            return httpx.Response(
                200,
                headers={"content-type": "text/html; charset=utf-8"},
                text=(
                    '<meta property="og:title" content="Example">'
                    '<script type="application/ld+json">{}</script>'
                    '<link rel="alternate" type="application/rss+xml" href="/feed.xml">'
                ),
                request=request,
            )
        raise AssertionError(f"unexpected request: {request.url}")

    scanner = Scanner(
        ScanConfig(request_delay_seconds=0),
        probes=OFFLINE_HTTP_PROBES,
        transport=httpx.MockTransport(handler),
    )
    snapshot = await scanner.scan("example.org")

    assert snapshot.domain == "example.org"
    assert snapshot.request_count == 4
    assert snapshot.errors == []
    assert snapshot.observations["crawler.robots_exists"].value is True
    assert snapshot.observations["crawler.ai_specific_user_agents"].value == ["gptbot"]
    assert snapshot.observations["crawler.ai_homepage_policies"].value["gptbot"] is False
    assert snapshot.observations["crawler.ai_homepage_policies"].value["ccbot"] is True
    assert snapshot.observations["human.homepage_accessible"].value is True
    assert snapshot.observations["metadata.sitemap_exists"].value is True
    assert snapshot.observations["metadata.sitemap_url_count"].value == 1
    assert snapshot.observations["metadata.json_ld"].value is True
    assert snapshot.observations["metadata.open_graph"].value is True
    assert snapshot.observations["metadata.feeds"].value == ["https://example.org/feed.xml"]
    assert snapshot.observations["human.paywall_detected"].outcome == (
        ObservationOutcome.NO_EVIDENCE
    )
    assert snapshot.observations["metadata.llms_txt_exists"].value is True

    path = write_snapshot(snapshot, tmp_path)
    assert path.exists()
    assert f'"run_id": "{snapshot.run_id}"' in path.read_text(encoding="utf-8")


@pytest.mark.asyncio
async def test_robots_disallow_skips_all_followup_requests() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/robots.txt"
        return httpx.Response(200, text="User-agent: *\nDisallow: /\n", request=request)

    scanner = Scanner(
        ScanConfig(request_delay_seconds=0),
        probes=OFFLINE_HTTP_PROBES,
        transport=httpx.MockTransport(handler),
    )
    snapshot = await scanner.scan("example.org")

    assert snapshot.request_count == 1
    assert snapshot.observations["crawler.homepage_policy_allowed"].value is False
    homepage = snapshot.observations["human.homepage_accessible"]
    assert homepage.value is None
    assert homepage.confidence == Confidence.UNKNOWN
    assert homepage.outcome == ObservationOutcome.SKIPPED
    assert {
        "human.homepage_accessible",
        "human.homepage_status",
        "human.homepage_final_url",
        "human.homepage_content_type",
    } <= snapshot.observations.keys()
    assert all(
        snapshot.observations[key].outcome == ObservationOutcome.SKIPPED
        for key in (
            "human.homepage_accessible",
            "human.homepage_status",
            "human.homepage_final_url",
            "human.homepage_content_type",
        )
    )
    assert snapshot.observations["human.paywall_detected"].outcome == ObservationOutcome.SKIPPED
    assert snapshot.observations["metadata.llms_txt_exists"].value is None


@pytest.mark.asyncio
async def test_inconclusive_robots_status_fails_closed() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/robots.txt"
        return httpx.Response(403, request=request)

    scanner = Scanner(
        ScanConfig(request_delay_seconds=0),
        probes=OFFLINE_HTTP_PROBES,
        transport=httpx.MockTransport(handler),
    )
    snapshot = await scanner.scan("example.org")

    assert snapshot.request_count == 1
    assert snapshot.observations["crawler.robots_exists"].value is None
    assert snapshot.observations["crawler.robots_exists"].outcome == (
        ObservationOutcome.NO_EVIDENCE
    )
    assert snapshot.observations["crawler.robots_status"].value == 403
    assert all(key in snapshot.observations for key in _robots_keys())
    assert snapshot.observations["human.homepage_accessible"].value is None


@pytest.mark.asyncio
async def test_truncated_robots_fails_closed() -> None:
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        assert request.url.path == "/robots.txt"
        return httpx.Response(
            200,
            text="User-agent: *\nAllow: /\nDisallow: /later\n",
            request=request,
        )

    scanner = Scanner(
        ScanConfig(request_delay_seconds=0, max_response_bytes=20),
        probes=(RobotsProbe(), HomepageProbe()),
        transport=httpx.MockTransport(handler),
    )
    snapshot = await scanner.scan("example.org")

    assert calls == ["/robots.txt"]
    assert snapshot.observations["crawler.robots_exists"].outcome == ObservationOutcome.ERROR
    assert snapshot.observations["crawler.robots_status"].value == 200
    assert snapshot.observations["human.homepage_accessible"].outcome == (
        ObservationOutcome.SKIPPED
    )
    assert snapshot.errors[0].probe == "robots"
    assert "truncated" in snapshot.errors[0].message


@pytest.mark.asyncio
async def test_missing_robots_records_unrestricted_policy() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/robots.txt"
        return httpx.Response(404, request=request)

    scanner = Scanner(
        ScanConfig(request_delay_seconds=0),
        probes=(RobotsProbe(),),
        transport=httpx.MockTransport(handler),
    )
    snapshot = await scanner.scan("example.org")

    assert snapshot.observations["crawler.homepage_policy_allowed"].value is True
    policies = snapshot.observations["crawler.ai_homepage_policies"].value
    assert policies["gptbot"] is True
    assert snapshot.observations["crawler.user_agents"].value == []
    assert snapshot.observations["crawler.ai_specific_user_agents"].value == []
    assert snapshot.observations["crawler.crawl_delays"].value == {}
    assert snapshot.observations["crawler.sitemaps"].value == []


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("status", "expected", "outcome"),
    [
        (200, True, ObservationOutcome.OBSERVED),
        (404, False, ObservationOutcome.OBSERVED),
        (500, None, ObservationOutcome.NO_EVIDENCE),
    ],
)
async def test_llms_txt_distinguishes_presence_absence_and_inconclusive_status(
    status: int,
    expected: bool | None,
    outcome: ObservationOutcome,
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            return httpx.Response(404, request=request)
        assert request.url.path == "/llms.txt"
        return httpx.Response(status, text="# Example\n\n> Documentation index", request=request)

    scanner = Scanner(
        ScanConfig(request_delay_seconds=0),
        probes=(RobotsProbe(), WellKnownProbe()),
        transport=httpx.MockTransport(handler),
    )
    snapshot = await scanner.scan("example.org")

    assert snapshot.observations["metadata.llms_txt_exists"].value is expected
    assert snapshot.observations["metadata.llms_txt_exists"].outcome == outcome
    assert snapshot.observations["metadata.llms_txt_status"].value == status


@pytest.mark.asyncio
@pytest.mark.parametrize("body", ["", "<html><body>Not found</body></html>", "Access denied"])
async def test_llms_txt_http_200_is_not_enough_to_establish_presence(body: str) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            return httpx.Response(404)
        return httpx.Response(200, text=body)

    scanner = Scanner(
        ScanConfig(request_delay_seconds=0),
        probes=(RobotsProbe(), WellKnownProbe()),
        transport=httpx.MockTransport(handler),
    )
    snapshot = await scanner.scan("example.org")
    assert snapshot.observations["metadata.llms_txt_exists"].value is None
    assert (
        snapshot.observations["metadata.llms_txt_exists"].outcome == ObservationOutcome.NO_EVIDENCE
    )


@pytest.mark.asyncio
async def test_html_robots_response_does_not_grant_followup_permission() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/robots.txt"
        return httpx.Response(200, text="<!doctype html><html>Access denied</html>")

    scanner = Scanner(
        ScanConfig(request_delay_seconds=0),
        probes=(RobotsProbe(), HomepageProbe()),
        transport=httpx.MockTransport(handler),
    )
    snapshot = await scanner.scan("example.org")
    assert snapshot.observations["crawler.robots_exists"].value is None
    assert snapshot.observations["human.homepage_accessible"].outcome == ObservationOutcome.SKIPPED


@pytest.mark.asyncio
async def test_scan_status_summary_survives_request_budget_exhaustion() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/robots.txt"
        return httpx.Response(404, request=request)

    scanner = Scanner(
        ScanConfig(request_budget=1, request_delay_seconds=0),
        probes=(RobotsProbe(), HomepageProbe()),
        transport=httpx.MockTransport(handler),
    )
    snapshot = await scanner.scan("example.org")

    assert snapshot.observations["crawler.http_status_distribution"].value == {"404": 1}
    assert snapshot.observations["crawler.http_403_frequency"].value["rate"] == 0.0
    assert snapshot.observations["crawler.http_429_frequency"].value["rate"] == 0.0
    assert snapshot.errors[0].probe == "homepage"
    assert "request budget" in snapshot.errors[0].message


@pytest.mark.asyncio
@pytest.mark.parametrize("destination", ["/private", "https://other.example.org/public"])
async def test_redirect_cannot_leave_known_robots_permission(destination: str) -> None:
    paths: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        paths.append(request.url.path)
        if request.url.path == "/robots.txt":
            return httpx.Response(200, text="User-agent: *\nDisallow: /private\n")
        if request.url.path == "/":
            return httpx.Response(302, headers={"location": destination})
        return httpx.Response(200, text="must not be fetched")

    snapshot = await Scanner(
        ScanConfig(request_delay_seconds=0),
        probes=(RobotsProbe(), HomepageProbe()),
        transport=httpx.MockTransport(handler),
    ).scan("example.org")
    assert paths == ["/robots.txt", "/"]
    assert snapshot.observations["human.homepage_accessible"].outcome == ObservationOutcome.ERROR
    assert snapshot.requests[-1].status_code == 302


@pytest.mark.asyncio
async def test_allowed_same_origin_redirect_still_collects_homepage() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            return httpx.Response(200, text="User-agent: *\nDisallow: /private\n")
        if request.url.path == "/":
            return httpx.Response(302, headers={"location": "https://example.org:443/public"})
        assert request.url.path == "/public"
        return httpx.Response(
            200, headers={"content-type": "text/html"}, text="<title>Public</title>"
        )

    snapshot = await Scanner(
        ScanConfig(request_delay_seconds=0),
        probes=(RobotsProbe(), HomepageProbe(), MetadataProbe()),
        transport=httpx.MockTransport(handler),
    ).scan("example.org")
    assert snapshot.observations["metadata.html_title"].value == "Public"
    assert snapshot.request_count == 3


@pytest.mark.asyncio
async def test_robots_redirect_cannot_reach_ceased_host(tmp_path: Path) -> None:
    cease_list = tmp_path / "cease.txt"
    cease_list.write_text("other.example.org\n")
    hosts: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        hosts.append(request.url.host)
        if request.url.host == "example.org":
            return httpx.Response(302, headers={"location": "https://other.example.org/robots.txt"})
        return httpx.Response(404)

    await Scanner(
        ScanConfig(request_delay_seconds=0, cease_list_path=cease_list),
        probes=(RobotsProbe(),),
        transport=httpx.MockTransport(handler),
    ).scan("example.org")
    assert hosts == ["example.org"]


@pytest.mark.asyncio
async def test_budget_exhaustion_does_not_discard_later_cached_or_disabled_results() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            return httpx.Response(404)
        return httpx.Response(
            200, headers={"content-type": "text/html"}, text="<title>Kept</title>"
        )

    snapshot = await Scanner(
        ScanConfig(request_delay_seconds=0, request_budget=2),
        probes=(
            RobotsProbe(),
            HomepageProbe(),
            WellKnownProbe(),
            MetadataProbe(),
            PreservationProbe(),
        ),
        transport=httpx.MockTransport(handler),
    ).scan("example.org")
    assert snapshot.request_count == 2
    assert snapshot.observations["metadata.html_title"].value == "Kept"
    assert (
        snapshot.observations["preservation.archive_coverage"].outcome == ObservationOutcome.SKIPPED
    )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("status", "content_type"),
    [(403, "text/html"), (200, "application/json")],
)
async def test_metadata_skips_error_pages_and_non_html(
    status: int,
    content_type: str,
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            return httpx.Response(404, request=request)
        if request.url.path == "/":
            return httpx.Response(
                status,
                headers={"content-type": content_type},
                text='<a href="/graphql">not homepage metadata</a>',
                request=request,
            )
        raise AssertionError(f"unexpected request: {request.url}")

    scanner = Scanner(
        ScanConfig(request_delay_seconds=0),
        probes=(RobotsProbe(), HomepageProbe(), MetadataProbe()),
        transport=httpx.MockTransport(handler),
    )
    snapshot = await scanner.scan("example.org")

    assert snapshot.observations["agent.interface_links"].value is None
    assert snapshot.observations["metadata.html_title"].value is None


@pytest.mark.asyncio
async def test_scan_outcome_exposes_typed_pacing_deferral() -> None:
    class ForcedDeferralProbe:
        name = "forced_deferral"

        async def collect(self, context: ProbeContext) -> dict[str, Observation]:
            context.shared["robots_allows_followup"] = True
            await context.client.set_domain_delay(context.origin, 30)
            result = await context.client.get(context.origin)
            assert result.error is not None
            assert result.deferred_until is not None
            return {}

    def handler(request: httpx.Request) -> httpx.Response:
        raise AssertionError(f"deferred request reached transport: {request.url}")

    scanner = Scanner(
        ScanConfig(request_delay_seconds=0, max_politeness_wait_seconds=1),
        probes=(ForcedDeferralProbe(),),
        transport=httpx.MockTransport(handler),
    )

    outcome = await scanner.scan_outcome("example.org")

    assert outcome.deferred_until is not None
    assert outcome.snapshot.request_count == 0


def _robots_keys() -> tuple[str, ...]:
    return (
        "crawler.robots_exists",
        "crawler.robots_status",
        "crawler.user_agents",
        "crawler.ai_specific_user_agents",
        "crawler.ai_homepage_policies",
        "crawler.crawl_delays",
        "crawler.sitemaps",
        "crawler.homepage_policy_allowed",
    )


@pytest.mark.asyncio
async def test_scanner_enforces_domain_wall_clock_budget() -> None:
    class SlowProbe:
        name = "slow"

        async def collect(self, _context: ProbeContext) -> dict[str, Observation]:
            await asyncio.sleep(1)
            return {}

    scanner = Scanner(
        ScanConfig(request_delay_seconds=0, domain_timeout_seconds=0.01),
        probes=(SlowProbe(),),
        transport=httpx.MockTransport(lambda request: httpx.Response(200, request=request)),
    )

    with pytest.raises(DomainScanTimedOut, match="domain scan exceeded"):
        await scanner.scan("example.org")
