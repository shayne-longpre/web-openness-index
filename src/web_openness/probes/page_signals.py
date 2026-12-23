import re
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit

from web_openness.client import FetchResult
from web_openness.meter_notice import MARKER as EXHAUSTED_METER_MARKER
from web_openness.meter_notice import UNKNOWN_BRANCH, MeterNotice, hidden_or_conditional
from web_openness.models import Confidence, Evidence, Observation, ObservationOutcome
from web_openness.probes.base import ProbeContext, mark_absences_inconclusive, observation
from web_openness.purchase_notice import PurchaseNotice
from web_openness.work_declarations import MAX_LICENSE_VALUES, MAX_VALUE_CHARS, work_declarations

MAX_JSON_LD_CHARS = 100_000
MAX_NOSCRIPT_CHARS = 4_096

ATTRIBUTE_MARKERS: dict[str, tuple[str, ...]] = {
    "paywall": (
        "metered-content",
        "paywall",
        "piano-offer",
        "subscription-wall",
        "tp-modal",
        "zephr-paywall",
    ),
    "cookie_wall": (
        "cookie-banner",
        "cookie-consent",
        "cookie-notice",
        "cybotcookiebotdialog",
        "didomi-host",
        "onetrust-banner-sdk",
        "onetrust-consent-sdk",
        "qc-cmp2-container",
        "usercentrics-root",
    ),
    "captcha": (
        "cf-turnstile",
        "g-recaptcha",
        "h-captcha",
    ),
}

URL_MARKERS: dict[str, tuple[str, ...]] = {
    "paywall": (
        "cdn.tinypass.com",
        "experience.tinypass.com",
        "piano.io",
        "pelcro.com",
        "poool.fr",
        "zephr.com",
    ),
    "cookie_wall": (
        "consentmanager.net",
        "cookiebot.com",
        "cookielaw.org",
        "didomi.io",
        "privacy-mgmt.com",
        "usercentrics.eu",
    ),
    "captcha": (
        "challenges.cloudflare.com/turnstile",
        "google.com/recaptcha",
        "gstatic.com/recaptcha",
        "hcaptcha.com",
    ),
}

JAVASCRIPT_REQUIRED = re.compile(
    r"\b(?:enable|turn on) javascript\b|\bjavascript (?:is )?required\b|"
    r"\brequires javascript\b",
    re.IGNORECASE,
)
LOGIN_NOTICE = re.compile(
    r"^(?:you must |please )?(?:log ?in|sign in) to "
    r"(?:view the secure area|read (?:this|the full) article|continue reading)[.!]?(?: ?\u00d7)?",
    re.I,
)
NOTICE_BOUNDARIES = {"p", "div", "section", "aside", "form", "h1", "h2", "h3", "h4", "li"}
PAID_GATE_HEADING = re.compile(
    r"(?:this (?:post|page) is for paying subscribers only|"
    r"the rest of this (?:resource|article|post|story) is for paid subscribers)[.!]?",
    re.I,
)


class PageSignalsHTMLParser(HTMLParser):
    """Extract bounded, high-precision declarations and barrier hints."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.markers: dict[str, set[str]] = {key: set() for key in ATTRIBUTE_MARKERS}
        self.license_hrefs: list[str] = []
        self.json_ld_documents: list[str] = []
        self._json_ld_parts: list[str] = []
        self._json_ld_chars = 0
        self._in_json_ld = False
        self._json_ld_overflow = False
        self._noscript_depth = 0
        self._noscript_parts: list[str] = []
        self._noscript_chars = 0
        self._inert: list[str] = []
        self._figure_depth = 0
        self.base_href: str | None = None
        self.has_password = False
        self._inside_form = False
        self.login_notice = False
        self._login_text = ""
        self.paid_notice = False
        self.purchase_notice = PurchaseNotice()
        self.meter_notice = MeterNotice()
        self._cta_wrappers: list[str] = []
        self._cta_heading = False
        self._heading_text = ""
        self._ignore_text = False

    @property
    def json_ld_incomplete(self) -> bool:
        return self._in_json_ld or self._json_ld_overflow

    @property
    def noscript_text(self) -> str:
        return " ".join("".join(self._noscript_parts).split())[:MAX_NOSCRIPT_CHARS]

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag = tag.lower()
        values = {key.lower(): value or "" for key, value in reversed(attrs)}
        if self.meter_notice.start(tag, values):
            self.purchase_notice.text(UNKNOWN_BRANCH)
            self._cta_heading = False
            if len(self._login_text) <= 512:
                self._login_text += UNKNOWN_BRANCH
        if tag in {"template", "svg", "math", "code", "pre"}:
            self._inert.append(tag)
        if self._inert:
            return
        if self.meter_notice.accepts_notice:
            self.purchase_notice.start(tag, values)
            if tag in NOTICE_BOUNDARIES:
                self._login_text = ""
        if tag == "form":
            self._inside_form = True
        if tag in {"div", "aside", "section"} and (
            self._cta_wrappers
            or {"gh-post-upgrade-cta", "cta-section"} & set(values.get("class", "").split())
            or (tag == "aside" and values.get("aria-label", "").casefold() == "subscriber content")
        ):
            self._cta_wrappers.append(tag)
        if tag in {"h1", "h2", "h3", "h4"}:
            self._cta_heading = bool(self._cta_wrappers)
            self._heading_text = ""
        if tag in {"script", "style", "textarea", "title"}:
            self._ignore_text = True
        if (
            tag == "input"
            and self._inside_form
            and values.get("type", "").lower() == "password"
            and self.meter_notice.accepts_notice
            and not hidden_or_conditional(values)
        ):
            self.has_password = True
        if tag == "base" and self.base_href is None and "href" in values:
            self.base_href = values["href"]
        if tag == "figure":
            self._figure_depth += 1
        self._record_attribute_markers(values)
        self._record_url_markers(values.get("src", ""))

        rels = {part.lower() for part in values.get("rel", "").split()}
        href = values.get("href", "").strip()
        if (
            tag in {"a", "link", "area"}
            and not self._figure_depth
            and not self._noscript_depth
            and "license" in rels
            and href
            and len(self.license_hrefs) < MAX_LICENSE_VALUES
        ):
            self.license_hrefs.append(href[:MAX_VALUE_CHARS])

        if (
            tag == "script"
            and not self._noscript_depth
            and values.get("type", "").partition(";")[0].strip().lower() == "application/ld+json"
        ):
            self._in_json_ld = True
            self._json_ld_parts = []
            self._json_ld_chars = 0
        if tag == "noscript":
            self._noscript_depth += 1

    def handle_endtag(self, tag: str) -> None:
        tag = tag.lower()
        if not self._inert and self.meter_notice.accepts_notice:
            self.purchase_notice.end(tag)
            if tag in NOTICE_BOUNDARIES:
                # Match a complete notice across inline tags, never a fragment of a negation.
                if len(self._login_text) <= 512:
                    notice = " ".join(self._login_text.split())
                    self.login_notice |= bool(LOGIN_NOTICE.fullmatch(notice))
                self._login_text = ""
        self.meter_notice.end(tag)
        if self._inert:
            if self._inert[-1] == tag:
                self._inert.pop()
            return
        if self._cta_wrappers and tag == self._cta_wrappers[-1]:
            self._cta_wrappers.pop()
        if tag == "form":
            self._inside_form = False
        if tag in {"h1", "h2", "h3", "h4"}:
            if self._cta_heading and len(self._heading_text) <= 512:
                self.paid_notice |= bool(
                    PAID_GATE_HEADING.fullmatch(" ".join(self._heading_text.split()))
                )
            self._cta_heading = False
        if tag in {"script", "style", "textarea", "title"}:
            self._ignore_text = False
        if tag == "figure" and self._figure_depth:
            self._figure_depth -= 1
        if tag == "script" and self._in_json_ld:
            document = "".join(self._json_ld_parts).strip()
            if document:
                self.json_ld_documents.append(document[:MAX_JSON_LD_CHARS])
            self._in_json_ld = False
            self._json_ld_parts = []
        if tag == "noscript" and self._noscript_depth:
            self._noscript_depth -= 1

    def handle_data(self, data: str) -> None:
        self.meter_notice.data(data)
        if (
            not self._ignore_text
            and not self._noscript_depth
            and not self._inert
            and self.meter_notice.accepts_notice
        ):
            self._login_text += data[: 513 - len(self._login_text)]
            self.purchase_notice.text(data)
            if self._cta_heading:
                self._heading_text += data[: 513 - len(self._heading_text)]
        if self._in_json_ld:
            chunk = data[: MAX_JSON_LD_CHARS - self._json_ld_chars]
            self._json_ld_overflow |= len(chunk) < len(data)
            if chunk:
                self._json_ld_parts.append(chunk)
                self._json_ld_chars += len(chunk)
        if self._noscript_depth:
            chunk = data[: MAX_NOSCRIPT_CHARS - self._noscript_chars]
            if chunk:
                self._noscript_parts.append(chunk)
                self._noscript_chars += len(chunk)

    def _record_attribute_markers(self, values: dict[str, str]) -> None:
        haystack = " ".join((values.get("id", ""), values.get("class", ""))).lower()
        normalized = "-".join(re.findall(r"[a-z0-9]+", haystack))
        for category, markers in ATTRIBUTE_MARKERS.items():
            for marker in markers:
                if marker == "paywall" and marker not in haystack.split():
                    continue  # A heading slug such as "how-to-add-a-paywall" is not a wall.
                if _bounded_marker_match(normalized, marker):
                    self.markers[category].add(f"dom:{marker}")

    def _record_url_markers(self, value: str) -> None:
        try:
            parsed = urlsplit(value)
            hostname = (parsed.hostname or "").lower().rstrip(".")
        except ValueError:
            return
        if parsed.scheme not in {"", "http", "https"} or not hostname:
            return
        for category, markers in URL_MARKERS.items():
            for marker in markers:
                host, _, path = marker.partition("/")
                host_matches = hostname == host or hostname.endswith(f".{host}")
                prefix = f"/{path}"
                path_matches = (
                    not path or parsed.path == prefix or parsed.path.startswith(f"{prefix}/")
                )
                if host_matches and path_matches:
                    self.markers[category].add(f"resource:{marker}")


class PageSignalsProbe:
    name = "page_signals"

    async def collect(self, context: ProbeContext) -> dict[str, Observation]:
        html = context.shared.get("homepage_html")
        evidence_value = context.shared.get("homepage_evidence")
        evidence = [evidence_value] if isinstance(evidence_value, Evidence) else []
        if not isinstance(html, str):
            return _unknown_page_signals(
                "homepage HTML was unavailable",
                evidence,
                outcome=_unavailable_outcome(context),
            )

        parser = PageSignalsHTMLParser()
        parser.feed(html)
        parser.paid_notice |= parser.meter_notice.subscription_notice or bool(
            PAID_GATE_HEADING.fullmatch(parser.meter_notice.selected_ghost_heading)
        )
        response = context.shared.get("homepage_response")
        base_url = (
            response.final_url
            if isinstance(response, FetchResult) and response.final_url
            else context.origin
        )
        structured = work_declarations(parser.json_ld_documents, base_url)
        try:
            link_base = urljoin(base_url, parser.base_href or "")
        except ValueError:
            link_base = base_url
        licenses = _license_values(link_base, parser.license_hrefs, structured.licenses)

        paywall_markers = set(parser.markers["paywall"])
        if parser.paid_notice:
            paywall_markers.add("text:subscription-notice")
        if parser.purchase_notice.found:
            paywall_markers.add("text:single-purchase-notice")
        if parser.meter_notice.found:
            paywall_markers.add(EXHAUSTED_METER_MARKER)
        if not parser.meter_notice.disabled:
            paywall_markers.update(parser.meter_notice.promotion_markers)
        unreadable = (
            structured.unreadable
            or parser.json_ld_incomplete
            or (isinstance(response, FetchResult) and response.truncated)
        )
        incomplete = structured.ambiguous or unreadable
        free_incomplete = incomplete or structured.free_unrecognized
        if not free_incomplete and set(structured.accessible_for_free) == {False}:
            paywall_markers.add("jsonld:isAccessibleForFree=false")
        if (
            not free_incomplete
            and True not in structured.accessible_for_free
            and parser.meter_notice.paid_category(base_url)
        ):
            paywall_markers.add("text:paid-category-offer")

        javascript_markers = (
            ["noscript:javascript-required"]
            if JAVASCRIPT_REQUIRED.search(parser.noscript_text)
            else []
        )

        observations = {
            "human.paywall_detected": _possible_detection(
                paywall_markers,
                "homepage structured-data declaration or known paywall markup/resource marker",
                evidence,
                score=0.8
                if parser.paid_notice
                or parser.purchase_notice.found
                or parser.meter_notice.found
                or "jsonld:isAccessibleForFree=false" in paywall_markers
                else 0.6,
            ),
            "human.cookie_wall_detected": _possible_detection(
                parser.markers["cookie_wall"],
                "known homepage consent-management markup or resource marker; "
                "visual state not evaluated",
                evidence,
            ),
            "human.captcha_detected": _possible_detection(
                parser.markers["captcha"],
                "known homepage CAPTCHA markup or resource marker; challenge state not evaluated",
                evidence,
            ),
            "human.javascript_required": _possible_detection(
                javascript_markers,
                "explicit bounded homepage noscript instruction; browser behavior not evaluated",
                evidence,
                score=0.8,
            ),
            "legal.license": observation(
                licenses,
                confidence=Confidence.CONFIRMED if licenses else Confidence.NO_EVIDENCE,
                score=1.0,
                method="explicit homepage rel=license link or JSON-LD license declaration",
                evidence=evidence,
            ),
            "economic.subscription_required": _subscription_observation(
                structured.requires_subscription,
                evidence,
            ),
        }
        if structured.subscription_unrecognized:
            observations["economic.subscription_required"] = observation(
                None,
                confidence=Confidence.UNKNOWN,
                score=0.0,
                method="unrecognized primary-work subscription value",
                evidence=evidence,
                outcome=ObservationOutcome.ERROR,
            )
        if not paywall_markers and (
            structured.free_unrecognized
            or len(set(structured.accessible_for_free)) > 1
            or (incomplete and False in structured.accessible_for_free)
        ):
            observations["human.paywall_detected"] = observation(
                None,
                confidence=Confidence.UNKNOWN,
                score=0.0,
                method="incomplete or conflicting primary-work free-access declarations",
                evidence=evidence,
                outcome=ObservationOutcome.ERROR,
            )
        # Identity can be ambiguous even when no node declares this property.
        # Absence then means no declaration found, not "free" or "permitted".
        for key, prop in (
            ("legal.license", "license"),
            ("economic.subscription_required", "requiresSubscription"),
        ):
            if unreadable or (structured.ambiguous and prop in structured.properties):
                observations[key] = observation(
                    None,
                    confidence=Confidence.UNKNOWN,
                    score=0.0,
                    method="primary-work declarations are incomplete or ambiguous",
                    evidence=evidence,
                    outcome=ObservationOutcome.ERROR,
                )
        if isinstance(response, FetchResult) and response.truncated:
            return mark_absences_inconclusive(
                observations,
                method="homepage HTML was truncated; absence could not be established",
                evidence=evidence,
            )
        return observations


def _possible_detection(
    markers: set[str] | list[str],
    method: str,
    evidence: list[Evidence],
    *,
    score: float = 0.6,
) -> Observation:
    ordered = sorted(markers)
    if not ordered:
        return observation(
            None,
            confidence=Confidence.NO_EVIDENCE,
            score=1.0,
            method=f"no {method}",
            evidence=evidence,
        )
    return observation(
        {"detected": True, "markers": ordered},
        confidence=Confidence.LIKELY if score >= 0.8 else Confidence.POSSIBLE,
        score=score,
        method=method,
        evidence=evidence,
    )


def _subscription_observation(values: list[bool], evidence: list[Evidence]) -> Observation:
    if len(set(values)) > 1:
        return observation(
            None,
            confidence=Confidence.UNKNOWN,
            score=0.0,
            method="conflicting primary-work subscription declarations",
            evidence=evidence,
            outcome=ObservationOutcome.ERROR,
        )
    if not values:
        return observation(
            None,
            confidence=Confidence.NO_EVIDENCE,
            score=1.0,
            method="no explicit homepage JSON-LD requiresSubscription declaration",
            evidence=evidence,
        )
    return observation(
        any(values),
        confidence=Confidence.CONFIRMED,
        score=1.0,
        method="explicit homepage JSON-LD requiresSubscription declaration",
        evidence=evidence,
    )


def _license_values(base_url: str, hrefs: list[str], declared: set[str]) -> list[str]:
    values = set(declared)
    for href in hrefs:
        try:
            resolved = urljoin(base_url, href)
            parsed = urlsplit(resolved)
        except ValueError:
            continue
        if (
            parsed.scheme in {"http", "https"}
            and parsed.hostname is not None
            and parsed.username is None
            and parsed.password is None
        ):
            values.add(resolved[:MAX_VALUE_CHARS])
    return sorted(values)[:MAX_LICENSE_VALUES]


def _bounded_marker_match(haystack: str, marker: str) -> bool:
    return bool(re.search(rf"(?:^|-){re.escape(marker)}(?:-|$)", haystack))


def _unavailable_outcome(context: ProbeContext) -> ObservationOutcome:
    if context.shared.get("robots_allows_followup") is not True:
        return ObservationOutcome.SKIPPED
    response = context.shared.get("homepage_response")
    if (
        isinstance(response, FetchResult)
        and response.error is None
        and response.status_code is not None
    ):
        return ObservationOutcome.SKIPPED
    return ObservationOutcome.ERROR


def _unknown_page_signals(
    method: str,
    evidence: list[Evidence],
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
            "human.paywall_detected",
            "human.cookie_wall_detected",
            "human.captcha_detected",
            "human.javascript_required",
            "legal.license",
            "economic.subscription_required",
        )
    }
