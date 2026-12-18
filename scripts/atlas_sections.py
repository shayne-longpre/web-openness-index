"""Editorial navigation for the Atlas, independent of validation and collector groups.

Each registry key has one primary home. The field guide remains authoritative for
its label, scope and all applicable audiences; none of those are redefined here.
"""

from collections import Counter
from collections.abc import Iterable

SECTIONS = {
    "Human Access": "What stands between a reader and the page?",
    "Crawler Access": "Do the rules differ for search, AI training and user requests?",
    "Agent & Machine Access": "Can software find tools, data feeds or a route to paid access?",
    "Policy & Reuse": "What permissions or restrictions does the publisher state?",
    "Preservation": "Can we find an archived copy, and what can be cached or revalidated?",
    "Technical Context": "Which network and delivery details help explain the observations?",
}

# These describe relevance to openness, not the reliability of the probe,
# the strength of a particular reading, or whether access is open or closed.
IMPORTANCE = {
    "Core": "Directly answers an access question.",
    "Supporting": "Helps interpret or verify an answer.",
    "Context": "Describes the site or scan.",
}


# Each check has one reporting question. The order is not a numerical weight.
def _question(topic: str, title: str, limit: str, *fields: str) -> dict[str, str | tuple[str, ...]]:
    return {"topic": topic, "title": title, "limit": limit, "fields": fields}


QUESTIONS = (
    _question(
        "Readers",
        "Must a reader pay or sign in?",
        "We look for a paid notice, sign-in requirement or subscription "
        "declaration. A missing clue does not mean free access.",
        "human.paywall_detected",
        "human.login_required",
        "economic.subscription_required",
    ),
    _question(
        "Readers",
        "What happened to the request?",
        "We record the status, rate limit and known challenge markers. Even a "
        "success code can accompany a challenge.",
        "human.http_access_disposition",
        "infrastructure.challenge_response",
        "human.rate_limited",
    ),
    _question(
        "Crawlers",
        "Which crawlers does this page exclude?",
        "We test ten names against the requested path and the default rule. We "
        "never impersonate a bot.",
        "crawler.purpose_policies",
        "crawler.declared_path_policies",
        "crawler.bot_categories",
    ),
    _question(
        "Reuse",
        "What reuse or previews does the site ask for?",
        "We record preferences about training, indexing and previews. They do not "
        "establish legal rights.",
        "crawler.content_signals",
        "crawler.page_directives",
    ),
    _question(
        "Browsers",
        "Does a browser show different prose?",
        "We compare paragraphs from two visits. Different text does not prove that "
        "a site targeted a crawler.",
        "crawler.browser_http_difference",
    ),
    _question(
        "Agents",
        "What can software discover?",
        "Feeds and tool links are leads. We check the structure of an advertised "
        "API description only when the rules permit.",
        "agent.openapi",
        "agent.mcp",
        "agent.agent_card",
        "metadata.feeds",
        "agent.interface_links",
    ),
    _question(
        "Agents",
        "Is there a sign of a licensing gateway?",
        "A TollBit domain record suggests a route to licensing. We do not sign up, "
        "pay or check prices.",
        "agent.tollbit_gateway",
    ),
    _question(
        "Context",
        "Which delivery services left a trace?",
        "Delivery and bot-control clues help explain a response. They cannot tell "
        "us which settings are active.",
        "infrastructure.bot_management_hints",
        "infrastructure.cdn",
    ),
)
FIRST_RELEASE = tuple(key for question in QUESTIONS for key in question["fields"])


def _group(
    subcategory: str, *, core: str = "", supporting: str = "", context: str = ""
) -> tuple[str, dict[str, str]]:
    return subcategory, {"Core": core, "Supporting": supporting, "Context": context}


# Full keys are intentional: no prefix rule silently classifies a new probe.
# Whitespace separates keys. The order here is the editorial reading order.
_GROUPS = {
    "Human Access": (
        _group(
            "Accounts & sign-in",
            core="human.login_required economic.registration_required",
            supporting=(
                "human.authentication_challenge human.browser_login_marker_visible "
                "economic.registration_links"
            ),
        ),
        _group(
            "Payment & reading limits",
            core="human.paywall_detected economic.subscription_required economic.metering",
            supporting=(
                "human.article_evidence human.browser_paywall_marker_visible economic.pricing_links"
            ),
        ),
        _group(
            "Consent, challenges & scripts",
            core="infrastructure.challenge_response",
            supporting=(
                "human.cookie_wall_detected human.browser_cookie_wall_marker_visible "
                "human.captcha_detected human.browser_captcha_marker_visible "
                "human.javascript_required"
            ),
        ),
        _group(
            "Page availability",
            core="human.http_access_disposition human.rate_limited",
            supporting=(
                "human.homepage_status human.homepage_accessible human.geographic_restriction"
            ),
            context="human.homepage_final_url human.homepage_content_type",
        ),
        _group(
            "Browser visit",
            supporting="browser.navigation browser.rendered_document",
            context="browser.network_summary",
        ),
    ),
    "Crawler Access": (
        _group(
            "Search, training & user requests",
            core="crawler.purpose_policies crawler.content_signals",
        ),
        _group("Indexing & previews", core="crawler.page_directives"),
        _group(
            "Declared crawl rules",
            core=(
                "crawler.homepage_policy_allowed crawler.declared_path_policies "
                "crawler.crawl_delays"
            ),
            supporting="crawler.robots_exists crawler.robots_status crawler.user_agents",
        ),
        _group(
            "AI crawlers & bot purposes",
            core="crawler.bot_categories crawler.ai_homepage_policies",
            supporting="crawler.ai_specific_user_agents",
        ),
        _group(
            "Responses to crawling",
            core="crawler.browser_http_difference",
            supporting=(
                "crawler.http_status_distribution infrastructure.bot_management_hints "
                "crawler.http_403_frequency crawler.http_429_frequency"
            ),
        ),
        _group(
            "Sitemaps & page discovery",
            supporting=(
                "crawler.sitemaps metadata.sitemap_exists metadata.sitemap_status "
                "metadata.sitemap_document_type metadata.sitemap_url_count "
                "metadata.sitemap_child_sitemap_count metadata.canonical_url"
            ),
        ),
    ),
    "Agent & Machine Access": (
        _group(
            "APIs & agent interfaces",
            core="agent.openapi agent.mcp agent.agent_card",
            supporting=(
                "agent.interface_links agent.api_documentation agent.graphql "
                "agent.a2a metadata.opensearch_url agent.access_declarations agent.api_operations"
            ),
        ),
        _group(
            "Machine access terms & sign-in",
            core="economic.api_pricing agent.tollbit_gateway",
            supporting="agent.oauth_metadata",
        ),
        _group(
            "Feeds & machine-readable guides",
            core="metadata.feeds",
            supporting="metadata.llms_txt_exists metadata.llms_txt_status",
        ),
        _group(
            "Page descriptions",
            supporting="metadata.json_ld metadata.json_ld_types",
            context=(
                "metadata.open_graph metadata.html_title metadata.html_language "
                "metadata.web_manifest_url"
            ),
        ),
    ),
    "Policy & Reuse": (
        _group(
            "Reuse licenses",
            core="legal.license",
            supporting="legal.license_links crawler.reuse_declarations",
        ),
        _group(
            "Scraping & AI terms",
            core="legal.scraping_restrictions legal.ai_restrictions",
            supporting="legal.policy_links",
        ),
    ),
    "Preservation": (
        _group("Archive index", core="preservation.archive_coverage preservation.archive_blocked"),
        _group(
            "Caching & repeat requests",
            supporting="preservation.cache_behavior infrastructure.cache_headers",
            context="preservation.cache_header_hints",
        ),
    ),
    "Technical Context": (
        _group(
            "Addresses & DNS",
            context=(
                "network.dns_resolved network.dns_addresses network.dns_address_count "
                "network.dns_ip_families network.dns_addresses_truncated "
                "network.dns_canonical_name network.dns_cname_chain network.dns_nameservers "
                "network.dns_soa_primary infrastructure.dns_provider"
            ),
        ),
        _group(
            "Encryption & certificates",
            context=(
                "network.tls_handshake network.tls_version network.tls_cipher "
                "network.tls_certificate_verified network.tls_certificate_issuer "
                "network.tls_certificate_not_before network.tls_certificate_not_after"
            ),
        ),
        _group(
            "HTTP & server details",
            context=(
                "network.http_version infrastructure.http3_advertised "
                "infrastructure.response_headers infrastructure.server_header "
                "infrastructure.security_headers infrastructure.content_encoding "
                "infrastructure.cache_status metadata.generator"
            ),
        ),
        _group(
            "Hosting & delivery providers",
            context=(
                "infrastructure.hosting_provider infrastructure.cdn infrastructure.cdn_hints "
                "infrastructure.edge_provider infrastructure.edge_service_hints "
                "infrastructure.edge_response_hints infrastructure.edge_location_hints "
                "infrastructure.waf infrastructure.response_cookie_fingerprints "
                "infrastructure.load_balancer_hints infrastructure.acceleration_hints"
            ),
        ),
    ),
}


def field_placements(field_keys: Iterable[str]) -> dict[str, dict[str, str]]:
    """Check exact, one-to-one registry coverage and return ordered display metadata."""
    counts = Counter(iter(field_keys))  # Count keys, even when given the guide mapping itself.
    if duplicates := sorted(key for key, count in counts.items() if count > 1):
        raise ValueError(f"Duplicate registry fields: {duplicates}")
    if _GROUPS.keys() != SECTIONS.keys():
        raise ValueError("Atlas field groups and section descriptions disagree")
    result: dict[str, dict[str, str]] = {}
    for section in SECTIONS:
        for subcategory, groups in _GROUPS[section]:
            for importance, keys in groups.items():
                for key in keys.split():
                    if key in result:
                        raise ValueError(f"Duplicate Atlas placement: {key}")
                    result[key] = {
                        "section": section,
                        "subcategory": subcategory,
                        "importance": importance,
                    }
    missing = sorted(counts.keys() - result.keys())
    stale = sorted(result.keys() - counts.keys())
    if missing or stale:
        raise ValueError(f"Atlas field placements: unassigned={missing}; not in registry={stale}")
    if len(set(FIRST_RELEASE)) != len(FIRST_RELEASE) or set(FIRST_RELEASE) - result.keys():
        raise ValueError("First-release measures must be distinct registered fields")
    ranks = {key: rank for rank, key in enumerate(FIRST_RELEASE)}
    return dict(
        sorted(
            result.items(),
            key=lambda pair: (
                list(SECTIONS).index(pair[1]["section"]),
                ranks.get(pair[0], len(ranks)),
                list(IMPORTANCE).index(pair[1]["importance"]),
            ),
        )
    )
