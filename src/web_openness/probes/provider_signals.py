"""Passive provider clues, never proof of deployment-wide blocking.

Sources and unvalidated cases: docs/provider-coverage.md. Cookie names are
case-sensitive. Header names have already been normalized by SiteClient.
"""

import re
from collections.abc import Iterable

from web_openness.client import FetchResult
from web_openness.models import Confidence, Observation
from web_openness.probes.base import evidence_from_fetch, observation


def _cdn_hints(headers: dict[str, str]) -> list[str]:
    hints = set()
    if headers.get("cf-ray") or headers.get("cf-cache-status"):
        hints.add("cloudflare")
    if headers.get("x-amz-cf-id"):
        hints.add("amazon_cloudfront")
    if headers.get("x-akamai-transformed") or headers.get("akamai-grn"):
        hints.add("akamai")
    if headers.get("fastly-debug-digest") or (
        headers.get("x-served-by")
        and re.search(r"(?:^|[\s,])fastly(?:$|[\s,])", headers.get("via", ""), re.I)
    ):
        hints.add("fastly")
    return sorted(hints)


def _challenge_responses(headers: dict[str, str], status: int) -> list[dict[str, str]]:
    found = []
    if headers.get("cf-mitigated", "").strip().lower() == "challenge":
        found.append({"provider": "cloudflare", "type": "challenge"})
    action = headers.get("x-amzn-waf-action", "").strip().lower()
    if (action, status) in {("challenge", 202), ("captcha", 405)}:
        found.append({"provider": "aws_waf", "type": action})
    if headers.get("x-sucuri-block"):
        found.append({"provider": "sucuri", "type": "block"})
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
        elif name in {"_px", "_px2", "_px3", "_pxhd", "_pxvid", "pxcts"}:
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


def provider_observations(responses: Iterable[FetchResult]) -> dict[str, Observation]:
    """Inspect every available robots/page response, including a policy stop.

    Never make a request. Empty hints mean no match in these responses, not that
    a provider is absent. Prefer the page's challenge if both responses have one.
    """
    usable = {
        result.requested_url: result
        for result in responses
        if result.error is None and result.status_code is not None
    }
    if not usable:
        return {}
    lists: dict[str, set[str]] = {
        key: set()
        for key in (
            "cdn",
            "edge_response_hints",
            "waf",
            "response_cookie_fingerprints",
            "bot_management_hints",
            "load_balancer_hints",
            "acceleration_hints",
        )
    }
    challenge = None
    for result in usable.values():
        headers = result.headers
        cdn = _cdn_hints(headers)
        lists["cdn"].update(cdn)
        lists["edge_response_hints"].update(cdn)
        for found in _challenge_responses(headers, result.status_code or 0):
            challenge = challenge or found
            lists["waf"].add(found["provider"])
            lists["edge_response_hints"].add(found["provider"])
        if headers.get("x-sucuri-id"):
            lists["edge_response_hints"].add("sucuri")
        if headers.get("x-iinfo") or headers.get("x-cdn", "").strip().lower() == "imperva":
            lists["edge_response_hints"].add("imperva")
        if headers.get("x-datadome", "").strip().lower() == "protected":
            lists["edge_response_hints"].add("datadome")
        if headers.get("x-wa-info"):
            lists["edge_response_hints"].add("f5")
            lists["acceleration_hints"].add("f5_big_ip")
        cookies = _cookie_fingerprints(result.cookie_names)
        lists["response_cookie_fingerprints"].update(cookies)
        for cookie in cookies:
            provider = cookie.split(":", 1)[0]
            if provider in {"akamai", "datadome", "human"} or cookie == "cloudflare:__cf_bm":
                lists["bot_management_hints"].add(provider)
            if cookie in {"cloudflare:__cflb", "f5:BIGipServer*"}:
                lists["load_balancer_hints"].add(provider)
    evidence = [
        evidence_from_fetch(result, note="passive provider check of this robots/page response")
        for result in usable.values()
    ]
    weaker = {"response_cookie_fingerprints", "bot_management_hints", "load_balancer_hints"}
    values = {
        f"infrastructure.{key}": observation(
            sorted(items),
            confidence=(
                (Confidence.POSSIBLE if key in weaker else Confidence.LIKELY)
                if items
                else Confidence.NO_EVIDENCE
            ),
            score=(0.6 if key in weaker else 0.8) if items else 0.0,
            method="documented/legacy passive markers across acquired robots and page responses",
            evidence=evidence,
        )
        for key, items in lists.items()
    }
    values["infrastructure.cdn_hints"] = values["infrastructure.cdn"]
    values["infrastructure.challenge_response"] = observation(
        challenge,
        confidence=Confidence.LIKELY if challenge else Confidence.NO_EVIDENCE,
        score=0.8 if challenge else 0.0,
        method="recognized challenge/block headers; source URL retained; not a site-wide policy",
        evidence=evidence,
    )
    return values
