"""Published preferences, not proof of enforcement. Never make a request as another bot."""

import re
from collections import defaultdict

from protego import Protego

from web_openness.client import MAX_STORED_HEADER_CHARS, FetchResult
from web_openness.models import Confidence, Evidence, Observation
from web_openness.probes.base import observation

# Each name appears once for comparison. Search indexes may also serve AI answers.
# Policy-only tokens are not crawlers and never enter these denominators.
PANEL = {
    "search": ("googlebot", "bingbot"),
    "ai_training": ("gptbot", "claudebot"),
    "ai_search": ("oai-searchbot", "claude-searchbot", "perplexitybot"),
    "user_requested": ("chatgpt-user", "claude-user", "perplexity-user"),
}


def access_rules(
    policy: Protego, text: str, url: str, evidence: list[Evidence]
) -> dict[str, Observation]:
    groups = {}
    for purpose, names in PANEL.items():
        denied = [name for name in names if not policy.can_fetch(url, name)]
        groups[purpose] = {
            "disallowed": denied,
            "allowed": [name for name in names if name not in denied],
            "total": len(names),
        }
    signals: dict[str, set[str]] = defaultdict(set)
    for line in text.lstrip("\ufeff").splitlines():
        key, _, body = line.partition("#")[0].partition(":")
        if key.strip().lower() != "content-signal":
            continue
        for item in body.lower().split(","):
            name, _, value = item.partition("=")
            name, value = name.strip(), value.strip()
            if name in {"search", "ai-input", "ai-train", "use"}:
                valid = {"immediate", "reference", "full"} if name == "use" else {"yes", "no"}
                signals[name].add(value if value in valid else "unrecognized")
    return {
        "crawler.purpose_policies": observation(
            groups,
            confidence=Confidence.CONFIRMED,
            score=1,
            evidence=evidence,
            method="robots rules at the requested path for ten fixed names, including defaults",
        ),
        "crawler.content_signals": observation(
            {key: sorted(values) for key, values in signals.items()},
            confidence=Confidence.CONFIRMED if signals else Confidence.NO_EVIDENCE,
            score=1,
            evidence=evidence,
            method="literal Content-Signal values anywhere in robots.txt; not resolved by audience",
        ),
    }


_PLAIN = {
    "all",
    "none",
    "index",
    "noindex",
    "follow",
    "nofollow",
    "nosnippet",
    "noimageindex",
    "notranslate",
    "indexifembedded",
    "noarchive",
    "nocache",
    "noai",
    "noimageai",
}
_PARAM = re.compile(
    r"max-(?:(?:snippet|video-preview):(?:-1|[0-9]+)|image-preview:(?:none|standard|large))"
)


def page_directives(
    meta: list[tuple[str, str]],
    response: FetchResult | None,
    evidence: list[Evidence],
    *,
    snippet_exclusions: set[str] | None = None,
) -> Observation:
    """Recognized declarations on HTML. Do not merge scopes or infer search visibility."""
    headers = response.robots_tags if response else ()
    if (
        (response and response.truncated)
        or len(headers) >= 32
        or any(len(line) >= MAX_STORED_HEADER_CHARS for line in headers)
    ):
        return observation(
            None,
            confidence=Confidence.UNKNOWN,
            score=0,
            evidence=evidence,
            method="incomplete HTML or robots header set",
        )
    found: dict[str, dict[str, set[str]]] = {}
    if snippet_exclusions:
        found["element"] = {"data-nosnippet": snippet_exclusions}
    for source, pairs in (("meta", meta), ("header", [("robots", h) for h in headers])):
        for scope, value in pairs:
            scope = scope.lower().strip()
            for part in value.lower().split(","):
                # A colon also appears in date/time values. Do not let a date or
                # unsupported parameter change the scope of the following rules.
                rule = ":".join(piece.strip() for piece in part.split(":"))
                prefix, sep, rest = rule.partition(":")
                if (
                    source == "header"
                    and sep
                    and not prefix.startswith("max-")
                    and prefix != "unavailable_after"
                    and re.fullmatch(r"[a-z_*-][a-z0-9_*-]{0,63}", prefix)
                ):
                    scope, rule = prefix, rest
                if not re.fullmatch(r"[a-z0-9_*-]{1,64}", scope):
                    continue
                tokens = rule.split()
                if tokens and all(t in _PLAIN or _PARAM.fullmatch(t) for t in tokens):
                    found.setdefault(source, {}).setdefault(scope, set()).update(tokens)
    return observation(
        {
            source: {name: sorted(rules) for name, rules in scopes.items()}
            for source, scopes in found.items()
        },
        confidence=Confidence.CONFIRMED if found else Confidence.NO_EVIDENCE,
        score=1,
        evidence=evidence,
        method="literal indexing, preview and AI directives on HTML by source and named audience",
    )
