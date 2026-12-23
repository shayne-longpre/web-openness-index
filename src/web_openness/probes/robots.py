from __future__ import annotations

import math
import re
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING
from urllib.parse import quote, urljoin, urlsplit

import httpx
from protego import Protego
from protego._urlpattern import _URLPattern

from web_openness.bots import (
    AI_AGENTS,
    CATALOG,
    DIRECTORY,
    DIRECTORY_TOKENS,
    category,
    operator_purpose,
)
from web_openness.models import Confidence, Evidence, Observation, ObservationOutcome, ProbeError
from web_openness.probes.access_rules import access_rules
from web_openness.probes.base import ProbeContext, evidence_from_fetch, observation
from web_openness.probes.provider_signals import challenge_actions

if TYPE_CHECKING:
    from protego._ruleset import _RuleSet

    from web_openness.client import FetchResult

KNOWN_AI_AGENTS = AI_AGENTS

ROBOTS_KEYS = (
    "crawler.robots_exists",
    "crawler.robots_status",
    "crawler.user_agents",
    "crawler.ai_specific_user_agents",
    "crawler.ai_homepage_policies",
    "crawler.crawl_delays",
    "crawler.sitemaps",
    "crawler.homepage_policy_allowed",
    "crawler.bot_categories",
    "crawler.declared_path_policies",
    "crawler.purpose_policies",
    "crawler.content_signals",
)


@dataclass(frozen=True, slots=True)
class ParsedRobots:
    user_agents: tuple[str, ...]
    ai_user_agents: tuple[str, ...]
    crawl_delays: dict[str, str]
    sitemaps: tuple[str, ...]
    policy: Protego
    extensions: Protego


def _product_key(name: str) -> str:
    # Protego silently registers "GPT*Bot" as "GPTBot" too. Escape literal
    # names on both input and lookup so only a solitary "*" is special.
    return "*" if name == "*" else quote(name.lower(), safe="").lower()


def _path_octets(value: str, *, pattern: bool = False) -> str:
    """RFC 9309 §2.2.2-3: decode unreserved escapes only; keep literal * and $ distinct."""

    def normalize(match: re.Match[str]) -> str:
        char = chr(int(match[0][1:], 16))
        if char.isascii() and (char.isalnum() or char in "-._~"):
            return char
        return match[0].upper()

    anchor = "$" if pattern and value.endswith("$") else ""
    safe = "/%?!'();:@&=+," + ("*" if pattern else "")
    encoded = quote(value.removesuffix(anchor), safe=safe)
    return re.sub(r"%[0-9A-Fa-f]{2}", normalize, encoded) + anchor


_Group = list[tuple[_URLPattern, bool]]


class _ProductPolicy(Protego):
    """Use Protego's glob matcher on the complete path and query, not the path alone."""

    groups: dict[str, list[_Group]]

    def can_fetch(self, url: str, user_agent: str) -> bool:
        match = self._get_matching_rule_set(user_agent)
        if not match or not match.user_agent:
            return True
        parts = urlsplit(url)
        query = "?" + parts.query if "?" in url.partition("#")[0] else ""
        path = _path_octets((parts.path or "/") + query)
        # Protego's default URL parser moves terminal $ ahead of the query and
        # invents an Allow for / from /index.html. Neither applies to this request.
        matches = (
            (rule.priority, allowed)
            for group in self.groups[match.user_agent]
            for rule, allowed in group
            if rule.match(path)
        )
        return max(matches, default=(0, True))[1]  # longest match; Allow wins a tie

    def _get_matching_rule_set(self, user_agent: str) -> _RuleSet | None:
        # Protego's default substring search lets e.g. "bot" override "*" for
        # GPTBot, and is quadratic when querying every declared group.
        name = user_agent.strip()
        return (
            self._user_agents.get(_product_key(name))
            or self._user_agents.get(_product_key(name.partition("/")[0]))
            or self._user_agents.get("*")
        )


def _robots_records(text: str) -> tuple[set[str], dict[str, list[_Group]], list[str]]:
    """Extensions cannot split a group of names before its rules (RFC 9309 §2.2.4)."""

    user_agents: set[str] = set()
    groups: dict[str, list[_Group]] = {}
    group: _Group = []
    in_rules = False
    extensions: list[str] = []
    sitemaps: list[str] = []
    for raw_line in text.splitlines():
        line = raw_line.split("#", maxsplit=1)[0].strip()
        key, separator, value = line.partition(":")
        if not separator:
            continue
        key, value = key.strip().lower(), value.strip()
        if key == "user-agent" and value:
            user_agents.add(value.lower())
            if in_rules:
                group = []
                in_rules = False
            token = _product_key(value)
            prior = groups.setdefault(token, [])
            if not prior or prior[-1] is not group:
                prior.append(group)
                extensions.append(f"User-agent: {token}")
        elif key in {"allow", "disallow"}:
            if key == "allow" and value and not value.startswith("/"):
                continue  # Malformed exceptions cannot grant a visit.
            if not in_rules:
                extensions.append("Disallow:")  # preserve the group boundary
                in_rules = True
            if value:
                # Redundant globs must not make a broad exception more specific.
                value = re.sub(r"\*{2,}", "*", value)
                if value.startswith("/"):
                    value = value.removesuffix("*")
                group.append((_URLPattern(_path_octets(value, pattern=True)), key == "allow"))
        elif key == "crawl-delay":
            extensions.append(line)
        elif key == "sitemap":
            sitemaps.append(line)
    # A site-wide Sitemap between names must not split their shared Crawl-delay.
    return user_agents, groups, extensions + sitemaps


def _looks_like_robots(text: str, content_type: str) -> bool:
    mime = content_type.partition(";")[0].strip().lower()
    if (
        mime not in {"", "text/plain", "application/text", "application/octet-stream"}
        or "\x00" in text
    ):
        return False
    # A blank or comment-only file is a valid empty policy. A 200 error page is not.
    lines = [
        line
        for raw in text.lstrip("\ufeff").splitlines()
        if (line := raw.partition("#")[0].strip())
    ]
    has_agent = has_group_rule = has_global_rule = False
    for line in lines:
        if (
            "\ufffd" in line
            or line.startswith("<")
            or re.search(r"<(?:!doctype\s+html|html\b|body\b)", line, re.I)
        ):
            return False
        key, sep, value = line.partition(":")
        if not sep:
            continue
        key = key.strip().lower()
        if key == "user-agent":
            if not value.strip():
                return False
            has_agent = True
        elif key in {"allow", "disallow", "crawl-delay"}:
            has_group_rule = True
        elif key in {"sitemap", "content-signal"} and value.strip():
            has_global_rule = True
    # An orphaned "Disallow: /" must not become an empty, permissive policy.
    if has_group_rule and not has_agent:
        return False
    # A mislabeled text response needs positive evidence, even if empty.
    if mime == "application/text":
        return has_agent
    return not lines or has_agent or has_global_rule


def _schedulable(delay: float) -> bool:
    """Never shorten a delay that our clock cannot represent."""
    try:
        datetime.now(UTC) + timedelta(seconds=delay)
    except (ValueError, OverflowError):
        return False
    return delay >= 0


def parse_robots(text: str) -> ParsedRobots:
    text = text.lstrip("\ufeff")
    user_agents, groups, extensions = _robots_records(text)
    policy = _ProductPolicy.parse("\n".join(extensions))
    policy.groups = groups
    crawl_delays = {
        agent: str(delay or 0).removesuffix(".0")
        for agent in user_agents
        if (delay := policy.crawl_delay(agent)) is not None and math.isfinite(delay) and delay >= 0
    }

    ai_user_agents = tuple(sorted(user_agents & KNOWN_AI_AGENTS))
    return ParsedRobots(
        user_agents=tuple(sorted(user_agents)),
        ai_user_agents=ai_user_agents,
        crawl_delays=dict(sorted(crawl_delays.items())),
        sitemaps=tuple(sorted(set(policy.sitemaps))),
        policy=policy,
        extensions=policy,
    )


class RobotsProbe:
    name = "robots"

    async def collect(self, context: ProbeContext) -> dict[str, Observation]:
        url = urljoin(f"{context.origin}/", "robots.txt")
        result = await context.client.get(url)
        return await self.interpret(context, result)

    async def interpret(self, context: ProbeContext, result: FetchResult) -> dict[str, Observation]:
        """Apply the same policy checks after a bounded redirect or offline replay."""
        url = urljoin(f"{context.origin}/", "robots.txt")
        if result.requested_url != url:
            raise ValueError("robots response belongs to a different origin or path")
        context.shared["robots_response"] = result
        evidence = [evidence_from_fetch(result)]
        status = result.status_code

        if result.error is not None:
            context.shared["robots_allows_followup"] = False
            context.errors.append(ProbeError(probe=self.name, message=result.error))
            return _unavailable_robots("robots.txt fetch failed", evidence=evidence)

        if result.truncated:
            context.shared["robots_allows_followup"] = False
            message = "robots.txt was truncated at the response-size limit"
            context.errors.append(ProbeError(probe=self.name, message=message))
            return _unavailable_robots(message, evidence=evidence, status=status)

        if challenge_actions(result) != []:
            context.shared["robots_allows_followup"] = False
            return _unavailable_robots(
                "robots.txt returned a challenge or an ambiguous challenge header",
                evidence=evidence,
                status=status,
                outcome=ObservationOutcome.NO_EVIDENCE,
            )

        missing = status in {404, 410}
        if status != 200 and not missing:
            context.shared["robots_allows_followup"] = False
            return _unavailable_robots(
                "robots.txt returned an inconclusive status",
                evidence=evidence,
                status=status,
                outcome=ObservationOutcome.NO_EVIDENCE,
            )

        text = "" if missing else result.decoded_text()
        if text is None or (
            not missing and not _looks_like_robots(text, result.headers.get("content-type", ""))
        ):
            context.shared["robots_allows_followup"] = False
            return _unavailable_robots(
                "robots.txt did not return a recognizable policy",
                evidence=evidence,
                status=status,
                outcome=ObservationOutcome.NO_EVIDENCE,
            )

        parsed = parse_robots(text)
        crawl_delay = parsed.extensions.crawl_delay(context.config.user_agent_token)
        if crawl_delay is None or _schedulable(crawl_delay):
            await context.client.set_domain_delay(
                url,
                crawl_delay if crawl_delay is not None else context.config.request_delay_seconds,
            )
            context.shared["robots_policy"] = parsed.policy
            context.shared["robots_allows_followup"] = parsed.policy.can_fetch(
                context.page_url, context.config.user_agent_token
            )
        else:
            context.shared["robots_allows_followup"] = False
            context.errors.append(
                ProbeError(
                    probe=self.name, message="Unschedulable Crawl-delay; no follow-up requests"
                )
            )
        homepage_url = urljoin(f"{context.origin}/", "/")
        allows_homepage = parsed.policy.can_fetch(homepage_url, context.config.user_agent_token)
        ai_homepage_policies = {
            agent: parsed.policy.can_fetch(homepage_url, agent) for agent in sorted(KNOWN_AI_AGENTS)
        }
        context.shared["robots_sitemaps"] = list(parsed.sitemaps)

        return {
            **access_rules(parsed.policy, text, context.page_url, evidence),
            "crawler.bot_categories": observation(
                {
                    "catalog_version": CATALOG.version,
                    "tokens": {token: category(token) for token in parsed.user_agents},
                    "operator_purposes": {
                        token: operator_purpose(token) for token in parsed.user_agents
                    },
                    "directory_retrieved_at": DIRECTORY.retrieved_at,
                    "directory_matches": {
                        token: {
                            "slug": bot.slug,
                            "operator": bot.operator,
                            "categories": bot.categories,
                        }
                        for token in parsed.user_agents
                        if (bot := DIRECTORY_TOKENS.get(token)) is not None
                    },
                },
                confidence=Confidence.CONFIRMED,
                score=1.0,
                method=(
                    "pinned directory categories and separately sourced operator uses for "
                    "literal declared names; no identity verification"
                ),
                evidence=evidence,
            ),
            "crawler.declared_path_policies": observation(
                {
                    "url": context.page_url,
                    "tokens": {
                        token: parsed.policy.can_fetch(context.page_url, token)
                        for token in parsed.user_agents
                    },
                    "unmatched": {
                        "allowed": parsed.policy.can_fetch(context.page_url, "*"),
                        "basis": "wildcard" if "*" in parsed.user_agents else "no_applicable_rule",
                    },
                },
                confidence=Confidence.CONFIRMED,
                score=1.0,
                method="robots permission for each declared token at the selected page path",
                evidence=evidence,
            ),
            "crawler.robots_exists": observation(
                not missing,
                confidence=Confidence.CONFIRMED,
                score=1.0,
                method="robots.txt was not present" if missing else "robots.txt returned HTTP 200",
                evidence=evidence,
            ),
            "crawler.robots_status": observation(
                status,
                confidence=Confidence.CONFIRMED,
                score=1.0,
                method="HTTP status",
                evidence=evidence,
            ),
            "crawler.user_agents": observation(
                list(parsed.user_agents),
                confidence=Confidence.CONFIRMED,
                score=1.0,
                method="robots.txt was not present" if missing else "robots.txt directive parsing",
                evidence=evidence,
            ),
            "crawler.ai_specific_user_agents": observation(
                list(parsed.ai_user_agents),
                confidence=Confidence.CONFIRMED,
                score=1.0,
                method="robots.txt user-agent matching",
                evidence=evidence,
            ),
            "crawler.ai_homepage_policies": observation(
                ai_homepage_policies,
                confidence=Confidence.CONFIRMED,
                score=1.0,
                method="robots.txt evaluation for known AI crawler user agents",
                evidence=evidence,
            ),
            "crawler.crawl_delays": observation(
                parsed.crawl_delays,
                confidence=Confidence.CONFIRMED,
                score=1.0,
                method="robots.txt was not present" if missing else "robots.txt directive parsing",
                evidence=evidence,
            ),
            "crawler.sitemaps": observation(
                list(parsed.sitemaps),
                confidence=Confidence.CONFIRMED,
                score=1.0,
                method="robots.txt sitemap directives",
                evidence=evidence,
            ),
            "crawler.homepage_policy_allowed": observation(
                allows_homepage,
                confidence=Confidence.CONFIRMED,
                score=1.0,
                method=f"robots.txt evaluation for {context.config.user_agent_token}",
                evidence=evidence,
            ),
        }


def _unavailable_robots(
    method: str,
    *,
    evidence: list[Evidence],
    status: int | None = None,
    outcome: ObservationOutcome = ObservationOutcome.ERROR,
) -> dict[str, Observation]:
    confidence = (
        Confidence.NO_EVIDENCE if outcome == ObservationOutcome.NO_EVIDENCE else Confidence.UNKNOWN
    )
    values = {
        key: observation(
            None,
            confidence=confidence,
            score=0.0,
            method=method,
            evidence=evidence,
            outcome=outcome,
        )
        for key in ROBOTS_KEYS
    }
    if status is not None:
        values["crawler.robots_status"] = observation(
            status,
            confidence=Confidence.CONFIRMED,
            score=1.0,
            method="HTTP status",
            evidence=evidence,
        )
    return values


def policy_allows(context: ProbeContext, url: str) -> bool:
    if context.shared.get("homepage_challenged"):
        return False
    try:
        source, target = httpx.URL(context.origin), httpx.URL(url)
    except httpx.InvalidURL:
        return False
    if (source.scheme, source.host, source.port) != (target.scheme, target.host, target.port):
        return False  # Another origin needs its own robots policy, including sibling hosts.
    policy = context.shared.get("robots_policy")
    if isinstance(policy, Protego):
        return policy.can_fetch(
            str(target.copy_with(fragment=None)), context.config.user_agent_token
        )
    return context.shared.get("robots_allows_followup") is True
