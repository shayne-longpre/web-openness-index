"""Passive provider clues, never proof of deployment-wide blocking.

Sources and unvalidated cases: docs/provider-coverage.md. Cookie names are
case-sensitive. Header names have already been normalized by SiteClient.
"""

import re
from collections.abc import Iterable

from web_openness.client import MAX_COOKIE_NAMES, MAX_STORED_HEADER_CHARS, FetchResult
from web_openness.models import Confidence, Observation
from web_openness.probes.base import evidence_from_fetch, evidence_from_request, observation


def _fastly_cache_node(value: str) -> bool:
    # Documented X-Served-By shapes: cache-jfk1041-JFK, cache-iad-kcgs7200179-IAD.
    match = re.fullmatch(r"cache-([a-z]{3})(?:-[a-z]+)?[0-9]+-([A-Z]{3})", value.strip())
    return bool(match and match[1].upper() == match[2])


def _cdn_hints(headers: dict[str, str]) -> list[str]:
    hints = set()
    if headers.get("cf-ray", "").strip() or headers.get("cf-cache-status", "").strip():
        hints.add("cloudflare")
    if headers.get("x-amz-cf-id", "").strip():
        hints.add("amazon_cloudfront")
    if headers.get("x-akamai-transformed", "").strip() or headers.get("akamai-grn", "").strip():
        hints.add("akamai")
    nodes = headers.get("x-served-by", "").split(",")
    # An upstream cache can prepend its own node (Nature and Springer).
    # Require the outermost node to match; an interior token alone is insufficient.
    if headers.get("fastly-debug-digest", "").strip() or (
        _fastly_cache_node(nodes[-1])
        and any(hop.strip().lower() == "1.1 varnish" for hop in headers.get("via", "").split(","))
    ):
        hints.add("fastly")
    return sorted(hints)


def _action_value(raw: str) -> str | None:
    # HTTPX joins repeated fields. Only accept complete, agreeing values.
    if len(raw) >= MAX_STORED_HEADER_CHARS:
        return None
    values = {part.strip(" \t").lower() for part in raw.split(",")}
    return values.pop() if len(values) == 1 else None


def challenge_actions(result: FetchResult) -> list[dict[str, str]] | None:
    """An empty list means no marker. None means conflicting or cut-off fields."""
    found = []
    cf = _action_value(result.headers.get("cf-mitigated", ""))
    action = _action_value(result.headers.get("x-amzn-waf-action", ""))
    if cf is None or action is None:
        return None
    if cf == "challenge":
        found.append({"provider": "cloudflare", "type": "challenge"})
    if action and (action, result.status_code) in {("challenge", 202), ("captcha", 405)}:
        found.append({"provider": "aws_waf", "type": action})
    return found


def _cookie_fingerprints(names: tuple[str, ...]) -> list[str]:
    fingerprints = set()
    for name in names:
        if name in {"__cf_bm", "cf_clearance", "__cflb"}:
            fingerprints.add(f"cloudflare:{name}")
        elif name in {"_abck", "ak_bmsc", "bm_sz", "bm_sv"}:
            fingerprints.add(f"akamai:{name}")
        elif name == "datadome":
            fingerprints.add("datadome:datadome")
        elif name in {"_px", "_px2", "_px3", "_pxhd", "_pxvid", "__pxvid", "pxcts"}:
            fingerprints.add(f"human:{name}")
        elif name == "aws-waf-token":
            fingerprints.add("aws_waf:aws-waf-token")
        elif re.fullmatch(r"(?:incap_ses_[0-9]+_[0-9]+|visid_incap_[0-9]+)", name):
            fingerprints.add("imperva:session_cookie")
        elif name.startswith("BIGipServer") and len(name) > len("BIGipServer"):
            fingerprints.add("f5:BIGipServer*")
        elif re.fullmatch(r"TS[0-9A-Fa-f]{8}(?:[0-9A-Fa-f]{3})?", name):
            fingerprints.add("f5:TS*")
    return sorted(fingerprints)


def _markers(result: FetchResult, challenges: list[dict[str, str]]) -> dict[str, set[str]]:
    headers = result.headers
    cdn = set(_cdn_hints(headers))
    challenge_providers = {action["provider"] for action in challenges}
    edge = cdn | challenge_providers
    cookies = set(_cookie_fingerprints(result.cookie_names))
    bot_controls = {
        c.split(":")[0]
        for c in cookies
        if c
        in {
            "akamai:_abck",
            "akamai:bm_sz",
            "akamai:bm_sv",
            "datadome:datadome",
            "human:_px",
            "human:_px2",
            "human:_px3",
            "human:_pxhd",
            "cloudflare:__cf_bm",
        }
    }
    balancing = {c.split(":")[0] for c in cookies if c in {"cloudflare:__cflb", "f5:BIGipServer*"}}
    acceleration = set()
    if headers.get("x-sucuri-id"):
        edge.add("sucuri")
    if headers.get("x-iinfo") or headers.get("x-cdn", "").strip().lower() == "imperva":
        edge.add("imperva")
    if headers.get("x-datadome", "").strip().lower() == "protected":
        edge.add("datadome")
    if headers.get("x-wa-info"):
        edge.add("f5")
        acceleration.add("f5_big_ip")
    if headers.get("server", "").strip().lower() == "volt-adc":
        edge.add("f5")
        balancing.add("f5_distributed_cloud")
    return {
        "cdn": cdn,
        # A Cloudflare interstitial can come from several products, not just its WAF.
        "waf": challenge_providers & {"aws_waf"},
        "edge_response_hints": edge,
        "response_cookie_fingerprints": cookies,
        "bot_management_hints": bot_controls,
        "load_balancer_hints": balancing,
        "acceleration_hints": acceleration,
    }


def provider_observations(responses: Iterable[FetchResult]) -> dict[str, Observation]:
    """Use acquired responses only. Preserve disagreement across responses."""
    checked = []
    challenges = []
    challenge_sources = []
    uncertain_action = False
    cookie_limit = False
    evidence = []
    for result in responses:
        cookie_limit |= len(result.cookie_names) >= MAX_COOKIE_NAMES
        if result.status_code is None:
            # A redirect or retry can set cookies before the next connection fails.
            prior = next((r for r in result.attempts if r.status_code is not None), None)
            if prior and result.cookie_names:
                source = evidence_from_request(
                    prior, note="cookie names from this request chain; final fetch failed"
                )
                checked.append((_markers(result, []), source))
            continue
        # A body read can fail after the headers arrived. Keep their markers;
        # a failure before a response supplies no such evidence.
        if result.error and not result.headers and not result.cookie_names:
            continue
        source = evidence_from_fetch(
            result,
            note="final headers; cookie names may come from any redirect or retry in this fetch",
        )
        evidence.append(source)
        actions = challenge_actions(result)
        checked.append((_markers(result, actions or []), source))
        if actions != []:
            uncertain_action |= actions is None
            challenges.extend(actions or [])
            challenge_sources.append(source)
    if not checked:
        return {}
    weaker = {"response_cookie_fingerprints", "bot_management_hints", "load_balancer_hints"}
    values = {}
    for key in checked[0][0]:
        items = set.union(*(markers[key] for markers, _ in checked))
        if not evidence and not items:
            continue
        # The bounded name list can conceal a later marker, including on redirects.
        if key in weaker and cookie_limit and not items:
            values[f"infrastructure.{key}"] = observation(
                None,
                confidence=Confidence.UNKNOWN,
                score=0.0,
                method="cookie-name limit reached; absence is inconclusive",
                evidence=evidence,
            )
            continue
        values[f"infrastructure.{key}"] = observation(
            sorted(items),
            confidence=(
                (Confidence.POSSIBLE if key in weaker else Confidence.LIKELY)
                if items
                else Confidence.NO_EVIDENCE
            ),
            score=(0.6 if key in weaker else 0.8) if items else 0.0,
            method="passive markers across acquired robots and page responses"
            + ("; cookie-name limit reached" if key in weaker and cookie_limit else ""),
            evidence=[source for markers, source in checked if markers[key]] or evidence,
        )
    if not evidence:
        return values
    values["infrastructure.cdn_hints"] = values["infrastructure.cdn"]
    if uncertain_action:
        confidence, method = Confidence.UNKNOWN, "conflicting or incomplete challenge header"
    elif not challenges:
        confidence, method = Confidence.NO_EVIDENCE, "no supported challenge header"
    elif all(action == challenges[0] for action in challenges):
        confidence, method = Confidence.LIKELY, "recognized challenge header; not site-wide policy"
    else:
        confidence, method = Confidence.UNKNOWN, "conflicting challenge headers; no single action"
    values["infrastructure.challenge_response"] = observation(
        challenges[0] if confidence == Confidence.LIKELY else None,
        confidence=confidence,
        score=0.8 if confidence == Confidence.LIKELY else 0.0,
        method=method,
        evidence=challenge_sources or evidence,
    )
    return values
