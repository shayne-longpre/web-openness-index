# Reading crawler rules — 29 November 2026

**35 of 113 fields are Ready; 57 have matching real-site comparisons.** Four more answers can now be used within the scopes below. All four come from one request to `/robots.txt`. They describe what the website **declares**, not what happens to a real bot.

| Field | What is Ready |
| --- | --- |
| `crawler.robots_exists` | Yes for a recognizable, complete rules response (including an empty text file); no for 404/410. A refusal, error, HTML fallback or unrecognizable document is unknown. |
| `crawler.homepage_policy_allowed` | Do the rules allow our scanner’s name at exactly `/`? Named rules take precedence over the wildcard; without applicable rules the answer is yes. A different path can have a different answer. |
| `crawler.ai_specific_user_agents` | Which explicitly declared names are on our [pinned AI-related list](reference-sources.md)? Matches ignore case, not spelling. A wildcard does not count as a name. Missing a name does not mean AI use is permitted or that the bot is not AI-related. |
| `crawler.crawl_delays` | The effective, finite, nonnegative delay in seconds for each declared group, including `*` if present. Zero is a value; an empty mapping means no usable delay was found. This extension is not a measured rate limit. |

## Which websites, and why?

| Sites | What the rules actually said |
| --- | --- |
| Reddit and LinkedIn | Both wildcard groups disallowed the root for our scanner. LinkedIn also declared named exceptions. We did not visit either homepage. |
| Google Calendar | The wildcard disallowed `/` but explicitly allowed `/$`: the root itself was allowed. This is why we check the path rather than just searching for “Disallow.” |
| Last.fm and GNU | Last.fm requested one second from Bingbot and Yandexbot, not from everyone. GNU requested four seconds from the wildcard group. |
| Daring Fireball, Simon Willison and Cloudflare | One named catalog match, a different single match, and five matches respectively. Cloudflare also named bots outside the pinned list. GNU’s comments and Radar's categories illustrate why a name match is not proof of purpose. |
| GitHub API and Example Domain | A 404 at the rules URL on each host: no file. That differs from Akamai and DataDome, whose 403s left the rules unknown. |

**Evidence:** [46 comparisons](../validation/results-2026-11-29-rules.json) against [labels read from the original responses](../validation/labels-2026-11-29-rules.json). Five new laptop GETs, all for rules files, one per host, no retries. All 18 labels for those five sites also matched the original live scanner snapshots. The other seven sites used saved responses. All twelve were replayed through the scanner with body-hash checks and no network fallback. The label file includes each source URL, capture time, status and body hash; raw bodies stay private. One reviewer labeled the cases; this is not a population accuracy estimate.

**Local regressions:** a plain-text error with status 200 must not grant permission; HTML examples must not count as rules. Fractional delays must not be rounded to six significant digits. An unrepresentable delay for our scanner must stop follow-up requests without erasing the declared path rule. [HTTP tests](../tests/test_http_local.py) check both the recorded fields and the requests that actually left the client.

**Providers are separate.** One [operator-published AWS WAF Challenge response](provider-coverage.md#operator-labeled-examples) now replays correctly. A second AWS operator published ordinary and challenged outcomes, but abbreviated the headers. No usable operator-labeled AWS CAPTCHA or Kasada response pair was found. Neither provider field was promoted.
