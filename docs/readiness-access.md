# Feed discovery and HTTP refusals — 29 November 2026

**31 of 113 fields are Ready; 56 have matching real-site comparisons.** Five fields graduated. They describe links a page publishes and responses our scanner received, not why a site made an access decision.

| Field | What is Ready |
| --- | --- |
| `metadata.feeds` | List distinct HTTP(S) links declared as alternate RSS, Atom or JSON Feed in the selected HTML. A generic JSON link is not enough. No feed is fetched or parsed. An invalid target, truncation or overflow makes the list inconclusive. |
| `crawler.http_status_distribution` | Count HTTP responses by status in this scan, including robots, other probes, redirects and retries. Browser and archive traffic are separate. A failed attempt without a status is not a response. |
| `crawler.http_403_frequency` | Count forbidden (403) responses and divide by all received statuses. This is not the fraction of a site's pages that are blocked. |
| `crawler.http_429_frequency` | Same denominator, for “too many requests” (429). With no responses, both fractions are unknown, not zero. |
| `human.rate_limited` | Did the selected page request or one of its redirects/retries receive 429? A later failure cannot erase a recorded 429. A skipped page or failed chain with no 429 remains unknown. This does not establish a site's rate-limit threshold. |

## Which websites, and why?

| Cases | What we checked |
| --- | --- |
| ardislu.dev and Community Builders | Each publisher's [own](https://github.com/ardislu/ardislu.dev/blob/HEAD/index.html) [source](https://github.com/ComBuildersES/ComBuildersES.github.io/blob/HEAD/index.html) and fetched HTML declared JSON Feed: relative JSON + Atom on one; absolute JSON + RSS on the other. |
| Manton Reece, Simon Willison, Daring Fireball, Python docs | RSS and Atom, an ordinary search link, or no feed. Manton's JSON links use generic `application/json`; we report its two RSS links, not all the feeds the publisher may offer. |
| ScrapingCourse | The operator [lists a Cloudflare challenge demo](https://www.scrapingcourse.com/). The ordinary index returned 200 with no challenge header; the labeled page returned 403 with `cf-mitigated: challenge`. The latter is not source HTML for feed discovery. One challenge in two requests is a 403 fraction of ½, **not** evidence that half the site is blocked. |
| HTTPBin and HTTPBingo | Each [HTTP](https://httpbin.org/) [test service](https://httpbingo.org/) returned the requested fixed 429 after a normal robots response. No traffic burst, retry or throttling experiment. |
| Saved Akamai, DataDome, Example Domain and HTTPBin captures | A 403 at robots stops the page check; the scan still reports the 403. A robots 404 plus page 200, or a page 402, is not a page 429. No new visits. |

**Evidence:** [8/8 feed comparisons](../validation/results-2026-11-29-feeds.json), [36/36 scan and page comparisons](../validation/results-2026-11-29-access.json), and [3/3 full-scan distributions](../validation/results-2026-11-29-full-scans.json). Feed bodies were not fetched; the captured page HTML was hash-checked before replay. Status replay used the robots/page responses only; the separate full-scan check used original four- and five-request snapshots. These are overlapping cases, not independent estimates of accuracy.

**Two corrections are on record.** The [initial status comparison](../validation/results-2026-11-29-access-initial.json) counted 15 mismatches because its comparator treated numerically equal JSON values (such as 0 and 0.0) as different. No labels changed. The [original live provider comparison](../validation/results-2026-11-29-challenge-before.json) correctly flagged one *collector* error: a Cloudflare challenge was also labeled a WAF. After separating those claims, [4/4 checks matched on replay](../validation/results-2026-11-29-challenge-pair.json).

**Traffic:** 14 laptop GETs (seven page cases, each with a robots check), no retries, JavaScript, login or challenge solving. Other comparisons reused saved responses. Local HTTP tests cover redirects, incomplete bodies, zero-response scans and policy stops. Labels were read separately from predictions, not independently annotated by two people.

**Still open:** [provider examples and gaps](provider-coverage.md#operator-labeled-examples). In particular, an ordinary response is a negative for a *visible challenge*, not proof the operator turned protection off.
