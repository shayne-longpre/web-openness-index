import asyncio
import codecs
import hashlib
import re
import socket
import ssl
import time
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, replace
from datetime import UTC, datetime

import httpx

from web_openness.config import ScanConfig
from web_openness.domains import registrable_domain
from web_openness.models import RequestRecord
from web_openness.politeness import SQLitePolitenessStore, parse_retry_after, politeness_key
from web_openness.redirects import recovery_url, redirect_reason
from web_openness.safety import URLSafetyError, dns_error_code, validate_public_url
from web_openness.site_identity import external_host

STORED_HEADERS = {
    "age",
    "akamai-grn",
    "alt-svc",
    "cache-control",
    "cdn-cache-control",
    "cf-apo-via",
    "cf-mitigated",
    "cf-ray",
    "cf-cache-status",
    "cloudflare-cdn-cache-control",
    "content-encoding",
    "content-language",
    "content-length",
    "content-security-policy",
    "content-type",
    "content-usage",
    "crawler-price",
    "cross-origin-embedder-policy",
    "date",
    "etag",
    "fastly-debug-digest",
    "last-modified",
    "link",
    "permissions-policy",
    "referrer-policy",
    "retry-after",
    "server",
    "server-timing",
    "strict-transport-security",
    "surrogate-control",
    "tdm-reservation",
    "via",
    "vary",
    "www-authenticate",
    "x-akamai-transformed",
    "x-amz-cf-id",
    "x-amzn-waf-action",
    "x-cache",
    "x-cdn",
    "x-datadome",
    "x-content-type-options",
    "x-frame-options",
    "x-iinfo",
    "x-served-by",
    "x-sucuri-id",
    "x-wa-info",
}
MAX_STORED_HEADER_CHARS = 4_096
BROWSER_POLICIES = {
    "content-security-policy",
    "permissions-policy",
    "cross-origin-embedder-policy",
    "cross-origin-resource-policy",
    "access-control-allow-origin",
}
MAX_BROWSER_POLICY_CHARS = 65_536
MAX_COOKIE_NAMES = 50
MAX_COOKIE_NAME_CHARS = 128
_COOKIE_NAME = re.compile(r"[!#$%&'*+.^_`|~0-9A-Za-z-]+\Z")


class RequestBudgetExceeded(RuntimeError):
    """Raised before a request would exceed the configured domain budget."""


@dataclass(frozen=True, slots=True)
class FetchResult:
    requested_url: str
    final_url: str | None
    status_code: int | None
    http_version: str | None
    headers: dict[str, str]
    body: bytes
    truncated: bool
    error: str | None
    evidence: RequestRecord
    attempts: tuple[RequestRecord, ...] = ()
    cookie_names: tuple[str, ...] = ()
    deferred_until: datetime | None = None
    # Multiple X-Robots-Tag lines can have different scopes; never comma-join them.
    robots_tags: tuple[str, ...] = ()
    safe_redirect: str | None = None
    redirect_stop: str | None = None
    failure_phase: str | None = None
    redirect_host: str | None = None

    def decoded_text(self) -> str | None:
        """Do not treat malformed bytes or a Python transformation codec as a policy."""
        try:
            header = self.headers.get("content-type", "")
            charset = httpx.Response(200, headers={"content-type": header}).charset_encoding
            encoding = codecs.lookup(charset or "utf-8").name
            if encoding in {"idna", "punycode", "raw-unicode-escape", "unicode-escape", "utf-7"}:
                return None
            # bytes.decode rejects binary codecs. Require a BOM for ambiguous byte order.
            if encoding in {"utf-16", "utf-32"} and not self.body.startswith(
                (codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE, codecs.BOM_UTF32_BE)
            ):
                return None
            return self.body.decode(encoding)
        except (LookupError, ValueError):
            return None

    @property
    def text(self) -> str:
        text = self.decoded_text()
        return text if text is not None else self.body.decode("utf-8", errors="replace")


@dataclass(frozen=True, slots=True)
class _AttemptOutcome:
    result: FetchResult
    next_url: str | None
    transient: bool
    retry_after_seconds: float | None


@dataclass(frozen=True, slots=True)
class _PacingRejection:
    error: str
    deferred_until: datetime


class SiteClient:
    """An async HTTP client that applies scan policy to every request.

    Public destinations are DNS-checked before real requests and every redirect.
    HTTPX does not expose connection-level DNS pinning, so deployments should also
    restrict outbound traffic at the network boundary. Mock transports skip DNS
    lookup to keep tests offline, but still receive URL and literal-IP checks.
    """

    def __init__(
        self,
        config: ScanConfig,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        request_allowed: Callable[[str], bool] | None = None,
        expanded_redirects: bool = False,
        browser_policies: bool = False,
        politeness_store: SQLitePolitenessStore | None = None,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self.config = config
        self.transport = transport
        self.request_allowed = request_allowed
        self.expanded_redirects = expanded_redirects
        self.browser_policies = browser_policies
        self.records: list[RequestRecord] = []
        self._client: httpx.AsyncClient | None = None
        self._politeness_store = politeness_store
        self._owns_politeness_store = False
        self._sleep = sleep
        self.deferred_until: datetime | None = None

    async def __aenter__(self) -> "SiteClient":
        if self._politeness_store is None:
            state_path = self.config.politeness_db_path or ":memory:"
            if isinstance(self.transport, httpx.MockTransport):
                state_path = ":memory:"
            self._politeness_store = SQLitePolitenessStore(state_path)
            self._owns_politeness_store = True
        self._client = httpx.AsyncClient(
            headers={
                "User-Agent": self.config.user_agent,
                "Accept": "text/html,application/xhtml+xml,text/plain;q=0.9,*/*;q=0.5",
            },
            http2=True,
            follow_redirects=False,
            max_redirects=self.config.max_redirects,
            timeout=self.config.timeout_seconds,
            transport=self.transport,
            trust_env=False,
        )
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: object | None,
    ) -> None:
        try:
            if self._client is not None:
                await self._client.aclose()
                self._client = None
        finally:
            if self._owns_politeness_store and self._politeness_store is not None:
                await self._politeness_store.close()
                self._politeness_store = None
                self._owns_politeness_store = False

    async def get(
        self,
        url: str,
        *,
        conditional_headers: Mapping[str, str] | None = None,
        asset_origin: str | None = None,
    ) -> FetchResult:
        if self._client is None:
            raise RuntimeError("SiteClient must be used as an async context manager")
        request_headers = _validated_conditional_headers(conditional_headers)
        if asset_origin is not None:
            # Only a pre-authorized, one-shot sibling asset may carry the page's origin.
            source, target = httpx.URL(asset_origin), httpx.URL(url)
            if (
                not self.browser_policies
                or self.request_allowed is None
                or self.config.max_redirects
                or self.config.transient_retry_limit
                or request_headers
                or asset_origin != f"https://{source.host}"
                or target.scheme != "https"
                or target.host == source.host
                or not target.path.endswith((".js", ".mjs", ".css"))
                or registrable_domain(target.host) != registrable_domain(source.host)
            ):
                raise ValueError("invalid sibling asset origin")
            request_headers = {"Origin": asset_origin}
        current_url = url
        redirects_followed = 0
        transient_retries = 0
        attempts: list[RequestRecord] = []
        cookie_names: set[str] = set()

        while True:
            if len(self.records) >= self.config.request_budget:
                raise RequestBudgetExceeded(
                    f"request budget of {self.config.request_budget} exhausted"
                )

            safety_error = (
                "RequestPolicyDenied: destination lacks permission or is on the cease list"
                if self.request_allowed is not None and not self.request_allowed(current_url)
                else await self._safety_error(current_url)
            )
            if safety_error is not None:
                result = self._rejected_result(url, current_url, safety_error)
                return replace(
                    result,
                    attempts=tuple(attempts),
                    cookie_names=tuple(sorted(cookie_names, key=str.lower)),
                )

            domain_key = politeness_key(current_url)
            pacing = await self._apply_persistent_pacing(domain_key)
            if isinstance(pacing, _PacingRejection):
                self.deferred_until = _latest_datetime(self.deferred_until, pacing.deferred_until)
                result = self._rejected_result(
                    url,
                    current_url,
                    pacing.error,
                    deferred_until=pacing.deferred_until,
                )
                return replace(
                    result,
                    attempts=tuple(attempts),
                    cookie_names=tuple(sorted(cookie_names, key=str.lower)),
                )

            outcome = await self._fetch_once(
                url,
                current_url,
                interval_seconds=pacing,
                conditional_headers=request_headers,
            )
            attempts.append(outcome.result.evidence)
            _merge_cookie_names(cookie_names, outcome.result.cookie_names)
            if outcome.transient:
                retry_delay = outcome.retry_after_seconds
                if retry_delay is None:
                    retry_delay = self.config.request_delay_seconds
                transient_state = await self._require_politeness_store().record_transient(
                    domain_key,
                    retry_after_seconds=retry_delay,
                    circuit_threshold=self.config.circuit_failure_threshold,
                    circuit_cooldown_seconds=self.config.circuit_cooldown_seconds,
                )
                if (
                    transient_state.circuit_until is not None
                    or transient_retries >= self.config.transient_retry_limit
                    or len(self.records) >= self.config.request_budget
                    or retry_delay > self.config.max_politeness_wait_seconds
                ):
                    return replace(
                        outcome.result,
                        attempts=tuple(attempts),
                        cookie_names=tuple(sorted(cookie_names, key=str.lower)),
                    )
                transient_retries += 1
                continue

            if outcome.result.error is None:
                await self._require_politeness_store().record_success(domain_key)
            if outcome.result.error is not None or outcome.next_url is None:
                return replace(
                    outcome.result,
                    attempts=tuple(attempts),
                    cookie_names=tuple(sorted(cookie_names, key=str.lower)),
                )
            if (
                redirects_followed >= self.config.max_redirects
                or len(self.records) >= self.config.request_budget
            ):
                return replace(
                    outcome.result,
                    error=(
                        f"TooManyRedirects: exceeded {self.config.max_redirects} redirects"
                        if redirects_followed >= self.config.max_redirects
                        else "RequestBudgetExceeded: no request left to follow redirect"
                    ),
                    attempts=tuple(attempts),
                    cookie_names=tuple(sorted(cookie_names, key=str.lower)),
                )

            redirects_followed += 1
            current_url = outcome.next_url
            # Validators are scoped to the selected representation. Never forward
            # them through a redirect, particularly one crossing origins.
            request_headers = None

    async def _fetch_once(
        self,
        original_url: str,
        attempt_url: str,
        *,
        interval_seconds: float,
        conditional_headers: dict[str, str] | None = None,
    ) -> _AttemptOutcome:
        if self._client is None:
            raise RuntimeError("SiteClient must be used as an async context manager")

        started_at = datetime.now(UTC)
        started_clock = time.monotonic()
        status_code: int | None = None
        final_url: str | None = None
        http_version: str | None = None
        response_headers: dict[str, str] = {}
        cookie_names: tuple[str, ...] = ()
        body = bytearray()
        truncated = False
        error: str | None = None
        next_url: str | None = None
        safe_redirect = None
        redirect_stop = None
        redirect_host = None
        transient = False
        retry_after_seconds: float | None = None
        robots_tags: tuple[str, ...] = ()
        failure_phase: str | None = None

        async def trace(event: str, _details: object) -> None:
            # Retain only the transport phase, never request objects or exception text.
            nonlocal failure_phase
            if failure_phase is None and re.fullmatch(
                r"(?:connection\.(?:connect_tcp|start_tls)|http(?:11|2)\."
                r"(?:send_request_headers|send_request_body|receive_response_headers|"
                r"receive_response_body))\.failed",
                event,
            ):
                failure_phase = event.removesuffix(".failed")

        try:
            # Keep the anonymous measurement stateless across redirects, retries and probes.
            self._client.cookies.clear()
            async with self._client.stream(
                "GET",
                attempt_url,
                headers=conditional_headers,
                extensions={"woi_interval": interval_seconds, "trace": trace},
            ) as response:
                status_code = response.status_code
                final_url = str(response.url)
                http_version = response.http_version
                if response.next_request is not None:
                    next_url = str(response.next_request.url)
                if response.status_code in {301, 302, 303, 307, 308}:
                    locations = response.headers.get_list("location")
                    if len(locations) == 1 and next_url:
                        safe_redirect = recovery_url(
                            attempt_url, locations[0], expanded=self.expanded_redirects
                        )
                    if not safe_redirect:
                        redirect_stop = redirect_reason(attempt_url, locations)
                        if redirect_stop == "different_site" and original_url == attempt_url:
                            redirect_host = external_host(attempt_url, locations[0])
                if status_code in {429, 503}:
                    transient = True
                    retry_after_seconds = parse_retry_after(response.headers.get("retry-after"))
                response_headers = {
                    key.lower(): value[:MAX_STORED_HEADER_CHARS]
                    for key, value in response.headers.items()
                    if key.lower() in STORED_HEADERS
                }
                # Chromium must apply the full policy. Only its in-memory client
                # keeps longer values; never increase the ordinary evidence limit.
                if self.browser_policies:
                    for key in BROWSER_POLICIES & response.headers.keys():
                        response_headers[key] = response.headers[key][:MAX_BROWSER_POLICY_CHARS]
                cookie_names = _extract_cookie_names(response.headers.get_list("set-cookie"))
                robots_tags = tuple(
                    v[:MAX_STORED_HEADER_CHARS]
                    for v in response.headers.get_list("x-robots-tag")[:32]
                )
                async for chunk in response.aiter_bytes():
                    remaining = self.config.max_response_bytes - len(body)
                    if remaining <= 0:
                        truncated = True
                        break
                    body.extend(chunk[:remaining])
                    if len(chunk) > remaining:
                        truncated = True
                        break
        except httpx.TransportError as exc:
            code = _transport_error_code(exc)
            transient = code not in {
                "URLSafetyError",
                "NonPublicAddress",
                "DNSNoAddress",
                "TLSCertificateError",
                "TLSError",
            }
            error = f"{code}: {exc}"
        except (httpx.HTTPError, httpx.InvalidURL) as exc:
            error = f"{type(exc).__name__}: {exc}"

        elapsed_ms = (time.monotonic() - started_clock) * 1000
        content_sha256 = hashlib.sha256(body).hexdigest() if body else None
        record = RequestRecord(
            requested_url=attempt_url,
            final_url=final_url,
            started_at=started_at,
            elapsed_ms=elapsed_ms,
            status_code=status_code,
            response_bytes=len(body),
            response_truncated=truncated,
            content_sha256=content_sha256,
            error=error,
        )
        self.records.append(record)
        return _AttemptOutcome(
            result=FetchResult(
                requested_url=original_url,
                final_url=final_url,
                status_code=status_code,
                http_version=http_version,
                headers=response_headers,
                body=bytes(body),
                truncated=truncated,
                error=error,
                evidence=record,
                attempts=(record,),
                cookie_names=cookie_names,
                robots_tags=robots_tags,
                safe_redirect=safe_redirect,
                redirect_stop=redirect_stop,
                redirect_host=redirect_host if not error and not truncated else None,
                failure_phase=failure_phase if error else None,
            ),
            next_url=next_url,
            transient=transient,
            retry_after_seconds=retry_after_seconds,
        )

    async def _apply_persistent_pacing(self, domain: str) -> _PacingRejection | float:
        reservation = await self._require_politeness_store().reserve(
            domain,
            interval_seconds=self.config.request_delay_seconds,
            max_wait_seconds=self.config.max_politeness_wait_seconds,
        )
        if reservation.circuit_until is not None:
            until = datetime.fromtimestamp(reservation.circuit_until, UTC)
            return _PacingRejection(
                error=f"DomainCircuitOpen: requests ceased until {until.isoformat()}",
                deferred_until=until,
            )
        if reservation.deferred_until is not None:
            until = datetime.fromtimestamp(reservation.deferred_until, UTC)
            return _PacingRejection(
                error=f"DomainDeferred: retry after {until.isoformat()}",
                deferred_until=until,
            )
        if reservation.wait_seconds > 0:
            await self._sleep(reservation.wait_seconds)
        return reservation.interval_seconds

    def _require_politeness_store(self) -> SQLitePolitenessStore:
        if self._politeness_store is None:
            raise RuntimeError("SiteClient must be used as an async context manager")
        return self._politeness_store

    async def set_domain_delay(self, url: str, interval_seconds: float) -> None:
        """Persist the robots-selected interval for this registrable domain."""

        await self._require_politeness_store().set_interval(
            politeness_key(url),
            max(interval_seconds, self.config.request_delay_seconds),
        )

    async def _safety_error(self, url: str) -> str | None:
        try:
            await validate_public_url(
                url,
                resolve_dns=not isinstance(self.transport, httpx.MockTransport),
                timeout=self.config.timeout_seconds,
            )
        except URLSafetyError as exc:
            detail = f"URLSafetyError: {exc}"
            return detail if exc.code == "URLSafetyError" else f"{exc.code}: {detail}"
        return None

    @staticmethod
    def _rejected_result(
        original_url: str,
        rejected_url: str,
        error: str,
        *,
        deferred_until: datetime | None = None,
    ) -> FetchResult:
        """Represent a rejected destination without counting it as an HTTP attempt."""

        record = RequestRecord(
            requested_url=rejected_url,
            started_at=datetime.now(UTC),
            elapsed_ms=0,
            response_bytes=0,
            error=error,
        )
        return FetchResult(
            requested_url=original_url,
            final_url=None,
            status_code=None,
            http_version=None,
            headers={},
            body=b"",
            truncated=False,
            error=error,
            evidence=record,
            deferred_until=deferred_until,
        )


def _transport_error_code(error: httpx.TransportError) -> str:
    """Recover typed causes wrapped by HTTPX, without matching error text."""
    if isinstance(error, httpx.ConnectError):
        cause = error.__cause__
        seen: set[BaseException] = set()
        while cause is not None and cause not in seen:
            seen.add(cause)
            if isinstance(cause, URLSafetyError):
                return cause.code
            if isinstance(cause, socket.gaierror):
                return dns_error_code(cause)
            if isinstance(cause, ssl.SSLCertVerificationError):
                return "TLSCertificateError"
            if isinstance(cause, ssl.SSLError):
                return "TLSError"
            if isinstance(cause, ConnectionRefusedError):
                return "ConnectionRefused"
            cause = cause.__cause__
    return type(error).__name__


def _validated_conditional_headers(
    headers: Mapping[str, str] | None,
) -> dict[str, str] | None:
    if headers is None:
        return None

    allowed = {"if-none-match", "if-modified-since"}
    validated: dict[str, str] = {}
    for raw_name, raw_value in headers.items():
        name = raw_name.strip().lower()
        if name not in allowed:
            raise ValueError(f"conditional request header is not allowed: {raw_name!r}")
        value = raw_value.strip()
        if not value or len(value) > MAX_STORED_HEADER_CHARS:
            raise ValueError(f"conditional request header {raw_name!r} has an invalid value")
        if any(ord(character) < 32 or ord(character) == 127 for character in value):
            raise ValueError(f"conditional request header {raw_name!r} contains control characters")
        validated[name] = value
    return validated or None


def _extract_cookie_names(headers: list[str]) -> tuple[str, ...]:
    names: set[str] = set()
    for header in headers:
        name, separator, _value = header.partition("=")
        candidate = name.strip()
        if (
            separator
            and len(candidate) <= MAX_COOKIE_NAME_CHARS
            and _COOKIE_NAME.fullmatch(candidate)
        ):
            names.add(candidate)
        if len(names) >= MAX_COOKIE_NAMES:
            break
    return tuple(sorted(names, key=str.lower))


def _merge_cookie_names(existing: set[str], incoming: tuple[str, ...]) -> None:
    for name in incoming:
        if name in existing:
            continue
        if len(existing) >= MAX_COOKIE_NAMES:
            return
        existing.add(name)


def _latest_datetime(first: datetime | None, second: datetime) -> datetime:
    return second if first is None else max(first, second)
