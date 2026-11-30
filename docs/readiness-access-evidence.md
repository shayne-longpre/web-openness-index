# What the rules allow and what HTTP returned — 29 November 2026

**38 of 113 fields are Ready; 58 have matching real-site comparisons.** Three more fields are Ready. They answer different questions: what a publisher declares for a bot, what status our request received, and whether the response advertised HTTP authentication. None proves a reader saw the content.

| Field | What is Ready |
| --- | --- |
| `crawler.ai_homepage_policies` | Allow or deny at exactly `/`, separately for every AI-related name in the [pinned catalog](reference-sources.md). A matching group takes precedence over the wildcard. A missing file means no rules; an unreadable one means unknown. No bot is impersonated. |
| `human.http_access_disposition` | Classify the **final** status: 2xx/3xx, 401, 402, 403, 429, 451, other 4xx, 5xx, or other. A 200 challenge can still be in the first bucket. Failed or skipped fetches do not get a status label. |
| `human.authentication_challenge` | Did the final page return 401 or advertise an authentication scheme in its bounded `WWW-Authenticate` header? Blank headers and parameter-only lookalikes do not count. A scheme can be advertised on a 200; it does not establish a login wall. |

## Which websites, and why?

| Cases | Independently inspected evidence |
| --- | --- |
| Daring Fireball and Nature | One and eleven cataloged names respectively were denied at the root; the other names were allowed there. |
| LinkedIn and Reddit | LinkedIn denied the wildcard but excepted three cataloged names at the root: Applebot, Claude-SearchBot and OAI-SearchBot. Reddit’s wildcard denied all 67. No visit as those bots. |
| Google Calendar, Example Domain and Akamai | A rule allowing exactly the root, a missing rules file (404), and an unreadable one (403). The first two produce permissive maps for different reasons; the last produces no map. |
| GitHub API, HTTPBin and HTTPBingo | GitHub’s [authenticated user endpoint](https://docs.github.com/en/rest/users/users#get-the-authenticated-user) returned 401 without a challenge header. HTTPBin’s 401 included Basic. [HTTPBingo’s echo fixture](https://httpbingo.org/) returned 200 **with** Basic. Fixed 402, 429, 451 and 503 responses tested status labels, not actual payment, throttling or geography. |
| ScrapingCourse, Example Domain and Akamai | A 403 challenge on a requested page; a 200 homepage and a saved 404 for `/llms.txt`; and a robots refusal where no page was requested. The 404 comes from a secondary URL in the original capture, not a new homepage visit. |

**Checks:** [Seven complete bot-map comparisons](../validation/results-2026-11-29-ai-root.json): six maps of 67 decisions and one unknown. [26 HTTP comparisons](../validation/results-2026-11-29-disposition.json) on 11 cases, including four checks of the still-limited login field. The labels record the [robots inputs](../validation/labels-2026-11-29-ai-root.json) and [HTTP inputs](../validation/labels-2026-11-29-disposition.json). All are one reviewer’s comparisons against captured inputs, not independent websites per cell or an accuracy estimate.

**Bug found:** the 200 advertising Basic was [incorrectly labeled “login required”](../validation/results-2026-11-29-disposition-before.json). With unchanged labels it now reports an authentication advertisement, but no evidence that login was required. Local HTTP tests also check redirect headers, blank challenges, transport failures and an unclassified status. The eight new laptop GETs were four robots/page pairs, no retries, credentials, browser use or provider probes. The rest was offline replay.

## Ten unfinished signals that matter most

Ranked by what each would add to the research question, not how quickly it could pass a test. Each row names the evidence needed for the **research claim**, not just a passing parser test.

| Rank | Signal and research use | What blocks Ready; what would finish it |
| ---: | --- | --- |
| 1 | `crawler.bot_categories` — distinguish AI training, search and user-triggered access | A name can have multiple purposes, disagree across sources or be unknown. Compare a frozen roster with operator descriptions, preserving multi-purpose, policy-only and unknown labels rather than forcing one bucket. |
| 2 | `legal.ai_restrictions` — distinguish restrictions on training from restrictions on other AI uses | English phrase matches on at most two linked documents can miss exceptions, quotations and permissions. Have two readers label the exact clause, activity and exception in a small public-policy set; validate only that scope. |
| 3 | `human.paywall_detected` — can a person read the article without paying? | A paywall script or paid-content tag can load on a free article. Compare labeled free articles, previews and hard walls from the same publishers in an ordinary logged-out view. |
| 4 | `human.login_required` — must the reader sign in? | A 401 is evidence of HTTP auth, but many form walls return 200. Label readable pages with optional sign-in alongside pages that actually withhold content; do not log in. |
| 5 | `legal.scraping_restrictions` — what automated collection do the terms restrict? | A reference to scraping is not necessarily a prohibition; conditions, consent and exceptions matter. Label short policy excerpts as permitted, prohibited, conditional or silent, then compare at clause level. |
| 6 | `crawler.browser_http_difference` — does plain HTTP get what a browser can read? | Two 200s can hide a shell versus an article; a browser limit can also interrupt rendering. Use same-URL HTTP/browser pairs labeled for readable content, shell, challenge and interrupted render. |
| 7 | `infrastructure.challenge_response` — did this response explicitly challenge access? | A generic denial does not identify a challenge. We have a Cloudflare pair and an AWS Challenge transcript, but not an operator-labeled AWS CAPTCHA response with headers. Obtain that and an ordinary control; treat Kasada separately unless an external marker is demonstrated. |
| 8 | `economic.subscription_required` — does the selected work declare a subscription requirement? | The parser combines declarations from different JSON-LD objects. Label the primary work, free/paid alternatives, related items and conflicts; keep “not free” distinct from “subscription required.” |
| 9 | `legal.license` — what reuse license is explicitly declared for this page or work? | A license on an embedded image need not cover the article. Label page-level links and primary-work JSON-LD separately from asset licenses, missing declarations and conflicting licenses. |
| 10 | `agent.openapi` — does the page point to a machine-readable API description? | A Swagger link can lead to prose, a UI, a broken URL or a real schema. Compare labeled links and, where permitted, read one bounded description; no API operation or authentication is needed. |

**Next move:** start with the bot-purpose audit and primary-work subscription/license labels; these need little or no new traffic. Have two people independently label the same small set of article and policy examples before tuning the wall or clause detectors. More IP addresses would not resolve label ambiguity.
