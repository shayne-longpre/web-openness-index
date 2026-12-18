# Signal table

This is the full 120-field registry, not 120 independent measures of openness. Names match snapshot keys so a reader can find the result without translating labels.

**Code exists** answers whether a collector path is implemented. **Live checked** answers whether independently inspected responses from real sites support it, including offline replays; N means validation is missing or has known mismatches, not that code is absent. **Maturity** describes the claim's limits: MVP, Limited, Alias, or Ready; see [the criteria](validation.md).

Current totals: **120 code paths, 76 fields with reviewed website comparisons, 59 Ready**. [First-release scope and audit](mvp-review.md) · [Progress by access type](access-atlas.html#evidence) · [Validation history](validation.md).

Groups describe use: **Crawlers**, **Humans**, **Discovery**, **Policy**, **Cost**, **Preservation**, **Context** (infrastructure), and **Diagnostic** (explaining collection). Keep context and diagnostics, but do not count them as openness scores. Browser/archive/cache checks are opt-in. HTML findings concern the homepage by default. With `--page`, they concern the selected `target_url`, including legacy `homepage_*` keys; they never describe the whole site.

| Signal Name | Group | What is it? | How to Measure | Code exists | Live checked | Maturity |
| --- | --- | --- | --- | :---: | :---: | --- |
| `human.article_evidence` | Humans | How much article text arrived alongside access notices? | Count marked paragraphs, free flags and supported English notices separately. Even a long preview may be incomplete. | Y | Y | Ready |
| `crawler.reuse_declarations` | Policy | Do the rules link to a license or contain a managed preference? | Identify absolute License links and labeled Cloudflare sections. Prices and other terms are experimental. | Y | Y | Ready |
| `agent.access_declarations` | Discovery | Does this response advertise machine guides or tools? | Identify static links in headers and HTML. Form and card details are experimental. | Y | Y | Ready |
| `agent.api_operations` | Discovery | What does the linked API say about requests and sign-in? | Count inline GET and POST operations in OpenAPI 3.1 JSON with inherited or cleared security. No operation is run. | Y | Y | Ready |
| `network.dns_resolved` | Diagnostic | Whether the hostname resolved during this scan. | Resolve public addresses; note that early failures may prevent a snapshot entirely. | Y | N | Limited |
| `network.dns_addresses` | Context | The bounded set of IP addresses returned for this host. | Record resolved public IPv4 and IPv6 addresses. | Y | N | MVP |
| `network.dns_address_count` | Context | How many addresses the stored answer contains. | Count the retained addresses, not every address the site might use. | Y | N | MVP |
| `network.dns_ip_families` | Context | Whether the answer contains IPv4, IPv6, or both. | Classify the returned addresses by IP version. | Y | N | MVP |
| `network.dns_addresses_truncated` | Diagnostic | Whether the address list exceeded the storage cap. | Compare the answer length with the retained-address limit. | Y | N | MVP |
| `network.dns_canonical_name` | Context | A DNS alias returned for the hostname. | Record the first alias from a traversal bounded to four CNAME hops. | Y | Y | Ready |
| `network.dns_cname_chain` | Context | DNS aliases connecting this hostname to another service. | Follow at most four CNAME hops and record whether the chain is complete. | Y | Y | MVP |
| `network.dns_nameservers` | Context | Nameservers returned for the inferred registrable domain. | Query NS at the inferred domain, which may not be the actual delegated zone. | Y | Y | Limited |
| `network.dns_soa_primary` | Context | The primary nameserver named in that domain's DNS authority record. | Query SOA at the inferred domain. | Y | N | Limited |
| `network.tls_handshake` | Diagnostic | Whether a secure connection was established. | Attempt a bounded TLS handshake for the hostname. | Y | N | MVP |
| `network.tls_version` | Context | The TLS version negotiated by this client. | Read the successful handshake's protocol version. | Y | N | MVP |
| `network.tls_cipher` | Context | The encryption suite chosen for this connection. | Read the negotiated cipher from the TLS session. | Y | N | MVP |
| `network.tls_certificate_not_before` | Diagnostic | When the certificate's validity period starts. | Read its not-before date. | Y | N | MVP |
| `network.tls_certificate_not_after` | Diagnostic | When the certificate's validity period ends. | Read its not-after date. | Y | N | MVP |
| `network.tls_certificate_issuer` | Context | Who issued the certificate presented to this client. | Read the issuer fields from the certificate. | Y | N | MVP |
| `network.tls_certificate_verified` | Diagnostic | Whether this client's certificate checks succeeded. | Use the TLS client's trust and hostname checks, not just the expiry date. | Y | N | MVP |
| `network.http_version` | Context | The HTTP version used for the fetched homepage. | Record the response's negotiated protocol. | Y | N | MVP |
| `infrastructure.response_headers` | Diagnostic | Selected response fields used to interpret the homepage. | Keep an allowlisted subset of homepage headers. | Y | N | MVP |
| `infrastructure.server_header` | Context | The server software name claimed by the response. | Read the Server header without assuming it is accurate. | Y | Y | Ready |
| `infrastructure.security_headers` | Context | Security-related browser instructions sent by the site. | Extract selected headers; their presence is not an openness measure. | Y | Y | Ready |
| `infrastructure.cache_headers` | Context | Selected instructions and status fields related to caching. | Extract Age, Cache-Control, CF-Cache-Status, and X-Cache from the homepage. | Y | Y | Ready |
| `infrastructure.cdn_hints` | Context | A compatibility copy of the CDN result. | Reuse `infrastructure.cdn`; do not count it twice. | Y | N | Alias |
| `infrastructure.cdn` | Context | Response markers suggesting a content-delivery provider. | Recognize four tested response-header families: Cloudflare, CloudFront, Akamai and Fastly. This does not establish a block. | Y | Y | Ready |
| `infrastructure.edge_response_hints` | Context | Provider-specific response markers from edge services. | Extract recognized header names and bounded values. | Y | Y | Limited |
| `infrastructure.waf` | Context | A response explicitly attributed to a firewall product. | Match the documented AWS WAF action/status pair; a Cloudflare challenge does not identify a product. | Y | N | Limited |
| `infrastructure.challenge_response` | Humans | Whether the response explicitly indicates a challenge. | Match Cloudflare’s challenge header or an AWS WAF action/status pair on acquired responses. | Y | Y | Ready |
| `infrastructure.cache_status` | Context | A reported cache hit, miss, or related status. | Parse cache-status headers, leaving generic X-Cache provider attribution unspecified. | Y | Y | Ready |
| `infrastructure.edge_location_hints` | Context | Location codes exposed by an edge provider. | Extract recognized response identifiers without treating them as user geography. | Y | Y | Ready |
| `infrastructure.http3_advertised` | Context | Whether the server advertises HTTP/3. | Check Alt-Svc for an HTTP/3 alternative; do not claim a successful HTTP/3 connection. | Y | Y | Ready |
| `infrastructure.content_encoding` | Context | Compression reported for the homepage response. | Read Content-Encoding. | Y | Y | Ready |
| `infrastructure.response_cookie_fingerprints` | Context | Known product clues in cookie names, not their values. | Match selected Set-Cookie names and discard cookie contents. | Y | Y | Limited |
| `infrastructure.bot_management_hints` | Context | Cookie names associated with bot controls. | Check responses for Cloudflare, DataDome, HUMAN and Akamai names; no rule or reason for a block is inferred. | Y | Y | Ready |
| `infrastructure.load_balancer_hints` | Context | Clues associated with traffic-routing products. | Match selected load-balancer cookie/header signatures. | Y | Y | Limited |
| `infrastructure.acceleration_hints` | Context | Clues associated with page-acceleration features. | Match a small set of response signatures. | Y | N | Limited |
| `infrastructure.edge_provider` | Context | Providers suggested by DNS aliases. | Match observed CNAME suffixes against the local provider rules. | Y | Y | Limited |
| `infrastructure.edge_service_hints` | Context | Narrow DNS clues about particular edge services. | Match known service-specific DNS patterns. | Y | N | Limited |
| `infrastructure.dns_provider` | Context | The likely operator of the observed nameservers. | Match NS names against provider suffixes. | Y | Y | Limited |
| `infrastructure.hosting_provider` | Context | Hosting platforms suggested by DNS names. | Match known hosting-domain suffixes, not the site's actual origin infrastructure. | Y | N | Limited |
| `crawler.purpose_policies` | Crawlers | Which of ten bots do the rules exclude from this URL? | Evaluate the selected path for web search, AI training, AI search and user-requested names; list allowed and disallowed names per group, including wildcard defaults. | Y | Y | Ready |
| `crawler.content_signals` | Policy | Which search, AI input, training or reuse preferences does the site publish? | Record distinct Content-Signal values in robots.txt, keeping conflicting values; do not infer a site-wide rule or assign them to specific bots. | Y | Y | Ready |
| `crawler.page_directives` | Crawlers | Does this HTML response state indexing or preview rules? | Keep robots meta and X-Robots-Tag instructions by audience on complete HTML. Separate passage-level data-nosnippet markers (exploratory); never infer compliance. | Y | Y | Ready |
| `crawler.robots_exists` | Crawlers | Whether the checked robots URL appears to supply a robots file. | Recognize a complete text policy (including empty); distinguish a 404/410 from a refusal or fallback. | Y | Y | Ready |
| `crawler.robots_status` | Diagnostic | The status returned when fetching crawler rules. | Record the robots response's HTTP status. | Y | Y | Ready |
| `crawler.user_agents` | Crawlers | All user-agent tokens declared in the robots file. | Parse User-agent directives independently of the AI shortlist. | Y | Y | Ready |
| `crawler.bot_categories` | Crawlers | Source-provided purposes for recognized declared bot names. | Keep the directory match separate from operator-reviewed uses for 11 names; retain multiple purposes, policy-only names and unknowns. | Y | Y | Ready |
| `crawler.declared_path_policies` | Crawlers | Rules at the selected path for declared bots and the unmatched-bot default. | Evaluate named groups and wildcard fallback with Protego; record the path and default-rule basis. | Y | Y | Ready |
| `crawler.ai_specific_user_agents` | Crawlers | Declared tokens that match the current AI shortlist. | Match declared tokens to the pinned external catalog; its selection is not exhaustive. | Y | Y | Ready |
| `crawler.ai_homepage_policies` | Crawlers | Homepage permission for the listed AI-related tokens. | Use Protego to evaluate the homepage for cataloged AI-related tokens; this is declared permission, not tested bot access. | Y | Y | Ready |
| `crawler.crawl_delays` | Crawlers | Declared waiting times for named crawlers. | Parse effective Crawl-delay values into a token-to-seconds-string mapping. | Y | Y | Ready |
| `crawler.sitemaps` | Discovery | Sitemap locations advertised in crawler rules. | Extract Sitemap directives without crawling their contents. | Y | Y | Ready |
| `crawler.homepage_policy_allowed` | Crawlers | Whether robots rules allow this scanner's homepage request. | Evaluate the configured scanner token at the homepage URL. | Y | Y | Ready |
| `crawler.http_status_distribution` | Diagnostic | Status counts across the scan's origin HTTP responses. | Count received statuses, including redirects and retries; exclude browser/archive traffic. | Y | Y | Ready |
| `crawler.http_403_frequency` | Diagnostic | How often origin requests received a forbidden response. | Divide 403 responses by all scanner HTTP responses, not by domains. | Y | Y | Ready |
| `crawler.http_429_frequency` | Diagnostic | How often origin requests were rate-limited. | Divide 429 responses by all scanner HTTP responses, not just robots requests. | Y | Y | Ready |
| `crawler.browser_http_difference` | Humans | Whether one direct request and one bounded browser visit returned different statuses or article paragraphs. | Compare normalized paragraphs only on eligible, complete, same-URL HTML. A main-only comparison is reported separately; neither measures visual access. | Y | Y | Ready |
| `browser.navigation` | Diagnostic | The optional browser's navigation result and final URL. | Record one bounded non-interactive homepage navigation. | Y | N | MVP |
| `browser.rendered_document` | Diagnostic | A small summary of the rendered page. | Read bounded title/language/element information after rendering. | Y | N | MVP |
| `browser.network_summary` | Diagnostic | Browser requests, transfers, and blocked-request counts. | Summarize the bounded browser run, whose limits may interrupt page loading. | Y | N | Limited |
| `human.homepage_accessible` | Humans | Whether direct HTTP returned a nominally successful status. | Classify the homepage's status; a 200 challenge page can still count as reachable. | Y | Y | Limited |
| `human.homepage_status` | Diagnostic | The final status of a completed page request, not proof of human access. | Record the status; retain error/skipped when collection cannot complete. | Y | Y | Ready |
| `human.homepage_final_url` | Diagnostic | Where the homepage request ended after redirects. | Record the final URL privately; public analysis exports strip queries, fragments, and credentials. | Y | N | MVP |
| `human.homepage_content_type` | Diagnostic | The response's Content-Type declaration, not a verified file format. | Record the bounded header string or its absence on a completed fetch. | Y | Y | Ready |
| `human.http_access_disposition` | Humans | What does the final response status say about this request? | Classify that status, not earlier redirects or whether the content is readable. | Y | Y | Ready |
| `human.authentication_challenge` | Humans | Did the final response indicate HTTP authentication? | Check for 401 or an advertised scheme in the bounded WWW-Authenticate header. | Y | Y | Ready |
| `human.login_required` | Humans | Evidence that this request required a login. | Record a 401 or a redirect to a password login page with an explicit notice; optional sign-in alone does not count. | Y | Y | Ready |
| `human.rate_limited` | Humans | Whether the homepage request chain encountered HTTP rate limiting. | Inspect 429 evidence from its redirects/retries, not every request in the scan. | Y | Y | Ready |
| `human.geographic_restriction` | Humans | An HTTP 451 legal-restriction hint, not proven geographic blocking. | Record the response marker; geography requires comparable scans from different locations. | Y | N | Limited |
| `human.paywall_detected` | Humans | Paywall clues in the returned page, not proof a reader must pay. | Look for a price to read, a subscriber notice, an article-limit purchase prompt, paid-work metadata, or weaker markup hints. | Y | Y | Ready |
| `human.cookie_wall_detected` | Humans | Consent-related markup, often just a nonblocking banner. | Match known consent-management markers; blocking is not measured. | Y | N | Limited |
| `human.captcha_detected` | Humans | CAPTCHA-related markup or resources. | Match known challenge widgets/resources without proving that access requires solving them. | Y | N | Limited |
| `human.javascript_required` | Humans | A page statement asking the visitor to enable JavaScript. | Search bounded noscript text for explicit phrases, not functional dependence. | Y | N | Limited |
| `human.browser_login_marker_visible` | Humans | A matching login marker appears visible in the optional render. | Test known selectors with the browser's visibility checks. | Y | N | Limited |
| `human.browser_paywall_marker_visible` | Humans | A matching paywall marker appears visible in the optional render. | Test known selectors; visibility does not prove content is blocked. | Y | N | Limited |
| `human.browser_cookie_wall_marker_visible` | Humans | A matching consent marker appears visible in the optional render. | Test known selectors without claiming a blocking cookie wall. | Y | N | Limited |
| `human.browser_captcha_marker_visible` | Humans | A matching CAPTCHA marker appears visible in the optional render. | Test known selectors without attempting the challenge. | Y | N | Limited |
| `preservation.cache_header_hints` | Preservation | A compatibility copy of the cache-header fields. | Reuse the homepage cache headers already in `infrastructure.cache_headers`. | Y | N | Alias |
| `metadata.sitemap_exists` | Discovery | Whether the single checked candidate is a recognizable sitemap. | Fetch one advertised/default URL and parse its XML; this is not a site-wide search or full schema validation. | Y | Y | Ready |
| `metadata.sitemap_status` | Diagnostic | The checked sitemap URL's HTTP status. | Record the selected candidate's response status. | Y | Y | Ready |
| `metadata.sitemap_document_type` | Discovery | Whether the checked XML lists URLs or child sitemaps. | Classify its root as urlset or sitemapindex. | Y | Y | Ready |
| `metadata.sitemap_url_count` | Discovery | Direct URL entries in the checked sitemap document. | Count parsed URL entries, not the site's total pages. | Y | Y | Ready |
| `metadata.sitemap_child_sitemap_count` | Discovery | Child sitemap references in the checked index. | Count entries without fetching child sitemaps. | Y | Y | Ready |
| `metadata.json_ld` | Discovery | Whether the homepage contains JSON-LD markup. | Find JSON-LD script elements without equating presence with valid semantics. | Y | Y | Ready |
| `metadata.json_ld_types` | Discovery | Object types declared in parseable JSON-LD. | Parse bounded JSON-LD and collect its type values. | Y | Y | MVP |
| `metadata.open_graph` | Discovery | Whether fetched HTML contains an Open Graph meta-tag marker. | Detect og:* name/property tags outside inert content; do not certify a complete preview. | Y | Y | Ready |
| `metadata.feeds` | Discovery | Feed links advertised in the homepage HTML. | Extract alternate links with RSS, Atom, or JSON Feed media types; do not fetch them. | Y | Y | Ready |
| `metadata.html_title` | Diagnostic | The homepage's declared title. | Read its title element. | Y | Y | MVP |
| `metadata.html_language` | Diagnostic | The language declared by the HTML document. | Read the first html element's lang attribute, not infer the language of the text. | Y | Y | Ready |
| `metadata.canonical_url` | Diagnostic | One unambiguous canonical URL declared in fetched HTML. | Resolve HTML link declarations against the document base; conflicts or incomplete input remain unknown. | Y | Y | Ready |
| `metadata.generator` | Context | Software named in the page's generator metadata. | Read the first nonempty generator meta value. | Y | Y | Ready |
| `metadata.web_manifest_url` | Discovery | A linked web-app manifest. | Extract the manifest link without checking installability. | Y | Y | Ready |
| `metadata.opensearch_url` | Discovery | A linked machine-readable search description. | Extract an OpenSearch description link without exercising search. | Y | Y | Ready |
| `agent.interface_links` | Discovery | The combined set of candidate machine-interface links. | Check HTML and HTTP Link headers for service relations, API catalogs, agent skills and sign-in guides, without calling tools. | Y | Y | Ready |
| `agent.openapi` | Discovery | A linked description recognized as OpenAPI JSON. | Check one permitted advertised description within budget; no API operations or remote references. | Y | Y | Ready |
| `agent.graphql` | Discovery | Links that look related to GraphQL. | Match candidate URLs, which may lead to documentation rather than an endpoint. | Y | N | Limited |
| `agent.oauth_metadata` | Discovery | Links resembling OAuth or OpenID discovery metadata. | Match discovery links, including OAuth protected-resource metadata; never authenticate. | Y | N | Limited |
| `agent.mcp` | Discovery | Links that look related to Model Context Protocol. | Match MCP hosts, paths and descriptors. External examples also count as links, not tools provided by the site. | Y | Y | Ready |
| `agent.a2a` | Discovery | Links that look related to Agent-to-Agent interfaces. | Check A2A and current or legacy agent-card paths, not actual capabilities. | Y | N | Limited |
| `agent.agent_card` | Discovery | Links that resemble agent description files. | Match candidate paths without checking the file or its capabilities. | Y | Y | Ready |
| `agent.api_documentation` | Discovery | Candidate API or developer documentation links. | Check service-doc relations and selected API or developer paths. | Y | N | Limited |
| `agent.tollbit_gateway` | Discovery | DNS evidence of a possible conventional TollBit gateway. | Check for an alias or delegation, then distinguish TollBit names, a verification record or generic DNS alone. | Y | Y | Ready |
| `legal.policy_links` | Policy | Candidate terms, privacy, or other policy links. | Extract strongly named links from homepage HTML. | Y | N | MVP |
| `legal.license_links` | Policy | Candidate links to licensing information. | Extract homepage links whose URL suggests licensing information. | Y | Y | MVP |
| `legal.license` | Policy | Explicit license declarations in homepage metadata. | Read HTML license relationships outside figures and metadata of an identifiable primary work; abstain on ambiguity. | Y | Y | Ready |
| `legal.scraping_restrictions` | Policy | Whether the examined text says visitors may not collect material automatically, or need permission to do so. | Look for a prohibition or permission requirement governing collection in English policy text; silence is not a grant. | Y | Y | Limited |
| `legal.ai_restrictions` | Policy | Whether the examined text restricts visitors’ use of the publisher’s material for AI. | Look for a restriction tied to AI use of the material; a rule for staff using AI to write is not a rule for readers. | Y | Y | Limited |
| `economic.pricing_links` | Cost | Candidate pricing-page links. | Extract strongly named pricing links from homepage HTML. | Y | N | MVP |
| `economic.registration_links` | Cost | Candidate registration or sign-up links. | Extract strongly named registration links without assuming registration is required. | Y | N | MVP |
| `economic.subscription_required` | Cost | Whether the selected work explicitly declares a subscription requirement. | Read requiresSubscription on the selected work; conflicting, ambiguous, or incomplete declarations are not a confirmed requirement. | Y | Y | Ready |
| `economic.registration_required` | Cost | Text that appears to require registration. | Match explicit phrases in bounded selected text, not actual access behavior. | Y | Y | Limited |
| `economic.metering` | Cost | Text describing usage limits or metered access. | Match a small English phrase set on selected pages. | Y | Y | Limited |
| `economic.api_pricing` | Cost | Text suggesting an API price or paid tier. | Match phrases on a selected pricing/API page without deriving complete costs. | Y | N | Limited |
| `preservation.archive_coverage` | Preservation | A bounded sample of archive-index records for the homepage URL. | Optionally query Wayback CDX; results are not domain-wide archival coverage. | Y | N | Limited |
| `preservation.archive_blocked` | Preservation | Whether the archive lookup reports a block/exclusion. | Interpret the archive-index response; do not infer replay accessibility from captures. | Y | N | Limited |
| `preservation.cache_behavior` | Preservation | The result of one optional conditional homepage request. | Send an observed validator and compare the response, not long-term preservability. | Y | N | Limited |
| `metadata.llms_txt_exists` | Discovery | Whether `/llms.txt` resembles the proposed Markdown guide format. | Require HTTP 200 and a Markdown heading, reject obvious HTML fallbacks, and distinguish 404/410. | Y | Y | MVP |
| `metadata.llms_txt_status` | Diagnostic | The HTTP status returned for `/llms.txt`. | Record the response status independently of format recognition. | Y | Y | MVP |

## Scope worth keeping

Validation on 28 November 2026: **35 live-checked fields, 78 without a matching baseline, 4 Ready**. The [latest tranche](readiness-core.md) defines Ready scopes and outcome coverage. The [earlier comparison record](validation-2026-11-28.md#live-test-results) retains mismatches and unavailable cases. These overlapping baselines are not universal accuracy estimates. Earlier positive `llms.txt` examples remain in the [four-site comparison](review-2026-11.md#independent-llmstxt-comparison).

Prioritize declared crawler rules, discoverable feeds/sitemaps/interfaces, explicit access declarations, and carefully named access markers. Retain status, DNS, TLS, and provider evidence to explain results—not to reward or penalize a technology choice. Treat candidate interfaces and archive results as separate exploratory outputs.

The current field names are preserved for compatibility. In a future schema change, rename `cookie_wall_detected` to a consent-marker field and `geographic_restriction` to a legal-restriction hint; a documentation warning alone does not fix misleading downstream labels. Remove the two exact aliases only with a migration note.

Definitions were checked against [the registry](../src/web_openness/signals.py) and [probe implementations](../src/web_openness/probes/). The [review](review-2026-11.md) distinguishes fixes made in this pass from unresolved limitations.
