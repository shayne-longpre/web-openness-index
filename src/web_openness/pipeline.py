import asyncio
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from urllib.parse import SplitResult, urlsplit, urlunsplit
from uuid import uuid4

import httpx

from web_openness import __version__
from web_openness.archive import ArchiveLookupClient
from web_openness.browser_policy import BrowserWorker
from web_openness.client import RequestBudgetExceeded, SiteClient
from web_openness.config import ScanConfig
from web_openness.domains import canonical_hostname
from web_openness.governance import CeaseList
from web_openness.models import (
    Confidence,
    DomainSnapshot,
    Observation,
    ObservationOutcome,
    ProbeError,
)
from web_openness.probes import (
    BrowserProbe,
    DNSMetadataProbe,
    HomepageProbe,
    MetadataProbe,
    NetworkProbe,
    OpenAPIProbe,
    PageSignalsProbe,
    PolicySignalsProbe,
    PreservationProbe,
    ResponseProbe,
    RobotsProbe,
    SitemapProbe,
    WellKnownProbe,
)
from web_openness.probes.base import Probe, ProbeContext, observation
from web_openness.probes.http_attempts import summarize_http_attempts
from web_openness.probes.robots import policy_allows
from web_openness.probes.static_access import StaticAccessProbe
from web_openness.safety import validate_public_url
from web_openness.signals import PROBE_SIGNALS
from web_openness.study_pages import save_shortlist

DEFAULT_PROBES: tuple[Probe, ...] = (
    NetworkProbe(),
    DNSMetadataProbe(),
    RobotsProbe(),
    SitemapProbe(),
    HomepageProbe(),
    ResponseProbe(),
    MetadataProbe(),
    OpenAPIProbe(),
    PageSignalsProbe(),
    StaticAccessProbe(),
    PolicySignalsProbe(),
    BrowserProbe(),
    WellKnownProbe(),
    PreservationProbe(),
)


class DomainScanTimedOut(TimeoutError):
    """Raised when a domain exceeds its total collection wall-clock budget."""


@dataclass(frozen=True, slots=True)
class ScanOutcome:
    snapshot: DomainSnapshot
    deferred_until: datetime | None = None


def normalize_target(target: str) -> tuple[str, str]:
    candidate = target.strip()
    if not candidate:
        raise ValueError("target must not be empty")
    if "://" not in candidate:
        candidate = f"https://{candidate}"
    parsed = urlsplit(candidate)
    if parsed.scheme not in {"http", "https"}:
        raise ValueError("target scheme must be http or https")
    if parsed.hostname is None:
        raise ValueError(f"target has no valid hostname: {target!r}")
    if parsed.username is not None or parsed.password is not None:
        raise ValueError("target must not include credentials")

    hostname = canonical_hostname(parsed.hostname)
    host = f"[{hostname}]" if ":" in hostname else hostname
    if parsed.port is not None:
        host = f"{host}:{parsed.port}"
    origin_parts = SplitResult(parsed.scheme, host, "", "", "")
    return hostname, urlunsplit(origin_parts).rstrip("/")


def page_target(target: str) -> str:
    """Retain an explicitly requested page path/query; fragments are not sent."""
    _, origin = normalize_target(target)
    parsed = urlsplit(target.strip() if "://" in target else f"https://{target.strip()}")
    query = "?" + parsed.query if "?" in target.partition("#")[0] else ""
    return str(httpx.URL(origin + (parsed.path or "/") + query))


class Scanner:
    def __init__(
        self,
        config: ScanConfig | None = None,
        *,
        probes: Iterable[Probe] = DEFAULT_PROBES,
        transport: httpx.AsyncBaseTransport | None = None,
        browser_worker: BrowserWorker | None = None,
        archive_client: ArchiveLookupClient | None = None,
    ) -> None:
        self.config = config or ScanConfig()
        self.probes = tuple(probes)
        self.transport = transport
        self.browser_worker = browser_worker
        self.archive_client = archive_client
        self.cease_list = (
            CeaseList.load(self.config.cease_list_path)
            if self.config.cease_list_path is not None
            else CeaseList.empty()
        )

    def require_target_allowed(self, target: str) -> None:
        domain, _origin = normalize_target(target)
        self._current_cease_list().require_allowed(domain)

    def _current_cease_list(self) -> CeaseList:
        if self.config.cease_list_path is not None:
            return CeaseList.load(self.config.cease_list_path)
        return self.cease_list

    async def scan(self, target: str) -> DomainSnapshot:
        return (await self.scan_outcome(target)).snapshot

    async def scan_outcome(self, target: str) -> ScanOutcome:
        try:
            async with asyncio.timeout(self.config.domain_timeout_seconds):
                return await self._scan_outcome(target)
        except TimeoutError as exc:
            raise DomainScanTimedOut(
                f"domain scan exceeded {self.config.domain_timeout_seconds:g} seconds"
            ) from exc

    async def _scan_outcome(self, target: str) -> ScanOutcome:
        domain, origin = normalize_target(target)
        cease_list = self._current_cease_list()
        cease_list.require_allowed(domain)
        await validate_public_url(
            origin,
            resolve_dns=not isinstance(self.transport, httpx.MockTransport),
        )
        started_at = datetime.now(UTC)
        observations: dict[str, Observation] = {}

        async with SiteClient(self.config, transport=self.transport) as client:
            context = ProbeContext(
                domain=domain,
                origin=origin,
                config=self.config,
                client=client,
                shared={"cease_list": cease_list},
                target_url=page_target(target) if self.config.page_mode else f"{origin}/",
            )
            if self.browser_worker is not None:
                context.shared["browser_worker"] = self.browser_worker
            if self.archive_client is not None:
                context.shared["archive_client"] = self.archive_client
            checking_robots = False

            def request_allowed(url: str) -> bool:
                try:
                    hostname = urlsplit(url).hostname
                    if hostname is None or cease_list.blocks(hostname):
                        return False
                except ValueError:
                    return False
                # Only the robots bootstrap can run without established robots permission.
                return checking_robots or policy_allows(context, url)

            client.request_allowed = request_allowed
            for probe in self.probes:
                checking_robots = probe.name == "robots"
                failure = "probe omitted a registered field"
                try:
                    probe_observations = await probe.collect(context)
                    overlap = observations.keys() & probe_observations.keys()
                    if overlap:
                        duplicate = ", ".join(sorted(overlap))
                        raise ValueError(f"probe emitted duplicate observations: {duplicate}")
                    observations.update(probe_observations)
                except RequestBudgetExceeded as exc:
                    failure = str(exc)
                    context.errors.append(ProbeError(probe=probe.name, message=str(exc)))
                except Exception as exc:  # Keep one detector from invalidating a scan.
                    failure = f"{type(exc).__name__}: {exc}"
                    context.errors.append(
                        ProbeError(probe=probe.name, message=f"{type(exc).__name__}: {exc}")
                    )
                for key in PROBE_SIGNALS.get(probe.name, ()):
                    if key not in observations:
                        observations[key] = observation(
                            None,
                            confidence=Confidence.UNKNOWN,
                            score=0.0,
                            method=f"{probe.name}: {failure}",
                            outcome=ObservationOutcome.ERROR,
                        )

            attempt_observations = summarize_http_attempts(client.records)
            overlap = observations.keys() & attempt_observations.keys()
            if overlap:
                duplicate = ", ".join(sorted(overlap))
                raise ValueError(f"HTTP summary emitted duplicate observations: {duplicate}")
            observations.update(attempt_observations)

            completed_at = datetime.now(UTC)
            snapshot = DomainSnapshot(
                run_id=str(uuid4()),
                domain=domain,
                origin=origin,
                target_url=context.page_url,
                started_at=started_at,
                completed_at=completed_at,
                collector_version=__version__,
                request_count=len(client.records),
                observations=observations,
                requests=client.records,
                errors=context.errors,
            )
            if self.config.study_dir and client.deferred_until is None:
                save_shortlist(self.config.study_dir, snapshot, context)
            return ScanOutcome(snapshot=snapshot, deferred_until=client.deferred_until)
