import re
from urllib.parse import urlsplit
from urllib.request import parse_http_list

from web_openness.client import FetchResult
from web_openness.models import (
    Confidence,
    Evidence,
    Observation,
    ObservationOutcome,
)
from web_openness.probes.base import ProbeContext, evidence_from_request, observation
from web_openness.probes.page_signals import PageSignalsHTMLParser
from web_openness.probes.provider_signals import provider_observations

SECURITY_HEADERS = (
    "content-security-policy",
    "permissions-policy",
    "referrer-policy",
    "strict-transport-security",
    "x-content-type-options",
    "x-frame-options",
)
CACHE_HEADERS = ("age", "cache-control", "cf-cache-status", "x-cache")
MAX_HEADER_VALUE_CHARS = 2_048
HTTP3_ALTERNATIVE = re.compile(r'h3(?:-[0-9]+)?="[^"\\]*:[0-9]+"(?:\s*;.*)?')
AUTH_SCHEME = re.compile(r"^[!#$%&'*+.^_`|~\w-]+(?:$|[ \t]+(?=[^= \t]))", re.ASCII)


class ResponseProbe:
    """Classify evidence already returned with the homepage response."""

    name = "homepage_response"

    async def collect(self, context: ProbeContext) -> dict[str, Observation]:
        value = context.shared.get("homepage_response")
        providers = provider_observations(
            result
            for result in (value, context.shared.get("robots_response"))
            if isinstance(result, FetchResult)
        )
        if not isinstance(value, FetchResult):
            outcome = (
                ObservationOutcome.SKIPPED
                if context.shared.get("robots_allows_followup") is not True
                else ObservationOutcome.ERROR
            )
            return {
                **_unknown_response("homepage response was unavailable", outcome=outcome),
                **providers,
            }

        attempts = value.attempts or (value.evidence,)
        evidence = [
            evidence_from_request(
                record,
                note="HTTP attempt in the homepage redirect/retry chain",
            )
            for record in attempts
        ]
        limited = [item for item in evidence if item.http_status == 429]
        rate_limit = observation(
            bool(limited),
            confidence=Confidence.CONFIRMED,
            score=1.0,
            method="HTTP 429 seen in the selected page's request chain",
            evidence=limited or evidence,
        )
        if value.error is not None or value.status_code is None:
            return {
                **_unknown_response(
                    "homepage request did not return a response",
                    evidence,
                    outcome=ObservationOutcome.ERROR,
                ),
                **providers,
                # A disconnect cannot erase a 429 already received. It cannot establish absence.
                **({"human.rate_limited": rate_limit} if limited else {}),
            }
        headers = {
            key: header_value[:MAX_HEADER_VALUE_CHARS]
            for key, header_value in sorted(value.headers.items())
        }
        security = sorted(key for key in SECURITY_HEADERS if key in headers)
        cache = {key: headers[key] for key in CACHE_HEADERS if key in headers}
        cache_status = _cache_status(headers)
        edge_locations = _edge_location_hints(headers)
        alternatives = parse_http_list(headers.get("alt-svc", ""))
        http3_advertised = "clear" not in alternatives and any(
            HTTP3_ALTERNATIVE.fullmatch(item) for item in alternatives
        )
        status = value.status_code
        final_evidence = [evidence_from_request(value.evidence, note="final page response")]
        http_version = getattr(value, "http_version", None)
        authentication_challenge = status == 401 or any(
            AUTH_SCHEME.match(part.strip())
            for part in parse_http_list(headers.get("www-authenticate", ""))
        )
        legal_restriction_attempts = tuple(
            record for record in attempts if record.status_code == 451
        )
        legal_restriction_evidence = [
            evidence_from_request(
                record,
                note="HTTP 451 in the homepage redirect/retry chain",
            )
            for record in legal_restriction_attempts
        ]

        return {
            **providers,
            "network.http_version": _known_or_no_evidence(
                http_version,
                "HTTP protocol reported by the HTTP client",
                evidence,
            ),
            "infrastructure.response_headers": observation(
                headers,
                confidence=Confidence.CONFIRMED,
                score=1.0,
                method="allowlisted homepage response headers",
                evidence=evidence,
            ),
            "infrastructure.server_header": _known_or_no_evidence(
                headers.get("server"),
                "homepage Server response header",
                evidence,
            ),
            "infrastructure.security_headers": observation(
                security,
                confidence=Confidence.CONFIRMED if security else Confidence.NO_EVIDENCE,
                score=1.0,
                method="presence of common browser security response headers",
                evidence=evidence,
            ),
            "infrastructure.cache_headers": observation(
                cache,
                confidence=Confidence.CONFIRMED if cache else Confidence.NO_EVIDENCE,
                score=1.0,
                method="allowlisted cache response headers",
                evidence=evidence,
            ),
            "infrastructure.cache_status": observation(
                cache_status,
                confidence=Confidence.CONFIRMED if cache_status else Confidence.NO_EVIDENCE,
                score=1.0,
                method="provider-specific cache outcome for this homepage response",
                evidence=evidence,
            ),
            "infrastructure.edge_location_hints": observation(
                edge_locations,
                confidence=Confidence.LIKELY if edge_locations else Confidence.NO_EVIDENCE,
                score=0.8 if edge_locations else 1.0,
                method="provider-specific edge request identifier suffix",
                evidence=evidence,
            ),
            "infrastructure.http3_advertised": observation(
                True if http3_advertised else None,
                confidence=Confidence.CONFIRMED if http3_advertised else Confidence.NO_EVIDENCE,
                score=1.0,
                method="h3 protocol token in the homepage Alt-Svc response header",
                evidence=evidence,
            ),
            "infrastructure.content_encoding": _known_or_no_evidence(
                headers.get("content-encoding"),
                "homepage Content-Encoding response header",
                evidence,
            ),
            "human.http_access_disposition": observation(
                _access_disposition(status),
                confidence=Confidence.CONFIRMED,
                score=1.0,
                method="final page HTTP status class; not a test of readable content",
                evidence=final_evidence,
            ),
            "human.authentication_challenge": observation(
                authentication_challenge,
                confidence=(
                    Confidence.CONFIRMED if authentication_challenge else Confidence.NO_EVIDENCE
                ),
                score=1.0,
                method="final page status 401 or scheme in bounded WWW-Authenticate header",
                evidence=final_evidence,
            ),
            "human.login_required": _login_requirement(
                value, context.shared.get("homepage_html"), final_evidence
            ),
            "human.rate_limited": rate_limit,
            "human.geographic_restriction": observation(
                ({"detected": True, "status": 451} if legal_restriction_attempts else None),
                confidence=(
                    Confidence.POSSIBLE if legal_restriction_attempts else Confidence.NO_EVIDENCE
                ),
                score=0.6 if legal_restriction_attempts else 1.0,
                method=(
                    "HTTP 451 observed; the legal restriction may be geographic or jurisdictional"
                    if legal_restriction_attempts
                    else "no HTTP 451 in the homepage request attempts"
                ),
                evidence=legal_restriction_evidence or evidence,
            ),
            "preservation.cache_header_hints": observation(
                cache,
                confidence=Confidence.CONFIRMED if cache else Confidence.NO_EVIDENCE,
                score=1.0,
                method=(
                    "cache-related homepage response headers; does not establish cache behavior"
                ),
                evidence=evidence,
            ),
        }


def _login_requirement(value: FetchResult, html: object, evidence: list[Evidence]) -> Observation:
    confidence = Confidence.CONFIRMED if value.status_code == 401 else Confidence.NO_EVIDENCE
    if (
        value.status_code == 200
        and value.final_url
        and value.final_url != value.requested_url
        and urlsplit(value.final_url).path.rstrip("/").rsplit("/", 1)[-1].lower()
        in {"login", "signin", "sign-in"}
    ):
        if value.truncated or not isinstance(html, str):
            confidence = Confidence.UNKNOWN
        if isinstance(html, str):
            parser = PageSignalsHTMLParser()
            parser.feed(html)
            if parser.has_password and parser.login_notice:
                confidence = Confidence.LIKELY
    return observation(
        True if confidence in {Confidence.CONFIRMED, Confidence.LIKELY} else None,
        confidence=confidence,
        score={Confidence.LIKELY: 0.8, Confidence.UNKNOWN: 0.0}.get(confidence, 1.0),
        method="incomplete login page after redirect"
        if confidence == Confidence.UNKNOWN
        else "final 401 or redirect to a password form with an explicit login notice",
        evidence=evidence,
    )


def _cache_status(headers: dict[str, str]) -> list[dict[str, str]]:
    statuses: list[dict[str, str]] = []
    if value := headers.get("cf-cache-status"):
        statuses.append({"provider": "cloudflare", "status": value.upper()})
    if value := headers.get("x-cache"):
        # An outer CDN may forward an origin's X-Cache unchanged.
        statuses.append({"provider": "unspecified", "status": value})
    return statuses


def _edge_location_hints(headers: dict[str, str]) -> dict[str, str]:
    locations: dict[str, str] = {}
    if value := headers.get("cf-ray"):
        identifier, separator, suffix = value.rpartition("-")
        if identifier and separator and re.fullmatch(r"[A-Za-z]{3}", suffix):
            locations["cloudflare"] = suffix.upper()
    return locations


def _access_disposition(status: int) -> str:
    if status == 401:
        return "authentication_required"
    if status == 402:
        return "payment_required"
    if status == 403:
        return "forbidden"
    if status == 429:
        return "rate_limited"
    if status == 451:
        return "unavailable_for_legal_reasons"
    if 200 <= status < 400:
        return "reachable"
    if 400 <= status < 500:
        return "other_client_error"
    if 500 <= status < 600:
        return "server_error"
    return "other_status"


def _known_or_no_evidence(
    value: object,
    method: str,
    evidence: list[Evidence],
) -> Observation:
    return observation(
        value,
        confidence=Confidence.CONFIRMED if value is not None else Confidence.NO_EVIDENCE,
        score=1.0,
        method=method,
        evidence=evidence,
    )


def _unknown_response(
    method: str,
    evidence: list[Evidence] | None = None,
    *,
    outcome: ObservationOutcome,
) -> dict[str, Observation]:
    return {
        key: observation(
            None,
            confidence=Confidence.UNKNOWN,
            score=0.0,
            method=method,
            evidence=evidence,
            outcome=outcome,
        )
        for key in (
            "network.http_version",
            "infrastructure.response_headers",
            "infrastructure.server_header",
            "infrastructure.security_headers",
            "infrastructure.cache_headers",
            "infrastructure.cdn_hints",
            "infrastructure.cdn",
            "infrastructure.edge_response_hints",
            "infrastructure.waf",
            "infrastructure.challenge_response",
            "infrastructure.cache_status",
            "infrastructure.edge_location_hints",
            "infrastructure.http3_advertised",
            "infrastructure.content_encoding",
            "infrastructure.response_cookie_fingerprints",
            "infrastructure.bot_management_hints",
            "infrastructure.load_balancer_hints",
            "infrastructure.acceleration_hints",
            "human.http_access_disposition",
            "human.authentication_challenge",
            "human.login_required",
            "human.rate_limited",
            "human.geographic_restriction",
            "preservation.cache_header_hints",
        )
    }
