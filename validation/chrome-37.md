# What we could measure · Chrome sample

**539 of 1,000 domains** have at least one measured check; **0** have all 37. A recorded gap is not a measurement.

319 usable landing pages · 105 usable second pages · 34 earlier exact-host visits reused.

**5 second pages** had a payment clue missing from the landing page. A clue can be a publisher declaration or markup, not a confirmed wall.

Counts below are domains, not requests. The landing page is the unit except for article evidence (selected work when visited), path comparisons and domain records. The separate work record preserves its own page results.

**Measured** includes a supported clue or a completed check that found none. No clue does not establish free access. **Partial** means some evidence survived an incomplete check. **N/A** requires a known missing prerequisite. Other gaps include restrictions, unclear results, skipped visits and errors.

Browser results come from replaying captured HTML, not a second live visit. No tools were invoked. A missing script makes a negative tool result inconclusive.

| Measured per domain | Domains |
| --- | ---: |
| 0 | 461 |
| 1-9 | 104 |
| 10-19 | 116 |
| 20-29 | 204 |
| 30-36 | 115 |
| 37 | 0 |

## What did each request return?

Each column counts each domain once. A missing file (404/410) and an empty or comment-only policy mean no published exclusions at that address. Neither promises access. A refusal at the rules file says nothing about the page.

Mislabeled policies were read offline only. Challenges require a recognized header. These request outcomes do not add extra checks to the 37.

| Outcome | robots.txt | Landing page |
| --- | ---: | ---: |
| Not attempted | 448 | 552 |
| Readable policy | 423 | 0 |
| Usable HTML | 0 | 319 |
| Challenge | 29 | 37 |
| Forbidden (403) without a challenge marker | 40 | 25 |
| Redirect | 6 | 34 |
| No matching record or interrupted | 12 | 12 |
| Not found or gone (404/410) | 11 | 1 |
| Transport error | 10 | 1 |
| Our crawler excluded by rules | 0 | 11 |
| Timeout | 7 | 0 |
| HTML instead of a policy | 5 | 0 |
| Plain policy served as HTML | 2 | 0 |
| Not acceptable (406) | 2 | 0 |
| Empty policy or comments only | 2 | 0 |
| Truncated | 0 | 2 |
| DNS lookup failed | 1 | 0 |
| Undecodable | 1 | 0 |
| Empty body with unsupported content type | 1 | 0 |
| Other client error | 0 | 1 |
| Stopped by our safety or pacing limits | 0 | 1 |
| Possible interstitial | 0 | 1 |
| No usable HTML body | 0 | 1 |
| Authentication required | 0 | 1 |
| Server error | 0 | 1 |

## Readers

| Question | Measured | Partial | N/A | Other gaps | Second page¹ |
| --- | ---: | ---: | ---: | ---: | ---: |
| Is there text outside scripts, or just an empty shell? | 312 | 0 | 0 | 688 | 102 |
| Does the page show a payment clue? | 319 | 0 | 0 | 681 | 105 |
| Did we receive a sign-in requirement? | 320 | 0 | 0 | 680 | 105 |
| Does the publisher explicitly require a subscription? | 289 | 0 | 0 | 711 | 101 |
| How much article prose arrived, with what notices? | 64 | 0 | 0 | 936 | 59 |
| Is there consent software in the page? | 319 | 0 | 0 | 681 | 105 |
| Which sign-in, payment, consent or CAPTCHA elements appeared? | 0 | 8 | 0 | 992 | 0 |
| Did comparable paragraphs change when rendered? | 0 | 59 | 0 | 941 | 0 |

## Crawlers

| Question | Measured | Partial | N/A | Other gaps | Second page¹ |
| --- | ---: | ---: | ---: | ---: | ---: |
| Which bots are excluded, grouped by purpose? | 438 | 0 | 0 | 562 | 107 |
| What applies to named bots and everyone else? | 438 | 0 | 0 | 562 | 107 |
| Do rules change between the landing page and the work? | 125 | 0 | 165 | 710 | — |
| Which kinds of bots does the publisher name? | 438 | 0 | 0 | 562 | 107 |
| Does the page restrict indexing, previews or AI use? | 319 | 3 | 0 | 678 | 105 |
| Does the publisher request a slower crawl? | 438 | 0 | 0 | 562 | 107 |
| Does the publisher point crawlers to a site map? | 438 | 0 | 0 | 562 | 107 |

## Reuse

| Question | Measured | Partial | N/A | Other gaps | Second page¹ |
| --- | ---: | ---: | ---: | ---: | ---: |
| What does the rules file say about AI training and use? | 438 | 0 | 0 | 562 | 107 |
| Are there machine-readable license, reuse or price clues? | 324 | 0 | 0 | 676 | 106 |
| Does this page explicitly link or declare a license? | 289 | 0 | 0 | 711 | 101 |

## Assistants and tools

| Question | Measured | Partial | N/A | Other gaps | Second page¹ |
| --- | ---: | ---: | ---: | ---: | ---: |
| Are guides, formats, skills or sign-in routes advertised? | 312 | 0 | 0 | 688 | 103 |
| Are there forms explicitly described as tools for an assistant? | 317 | 0 | 0 | 683 | 105 |
| Did any tool register in our browser replay? | 18 | 0 | 0 | 982 | 1 |
| Do tool names suggest reading, searching, asking or acting? | 18 | 0 | 0 | 982 | 1 |
| Do tool forms request automatic submission? | 1 | 0 | 316 | 683 | 1 |
| Does inline code reference the browser tool interface? | 317 | 0 | 0 | 683 | 105 |
| Does this page link to a possible MCP resource? | 314 | 0 | 0 | 686 | 103 |
| Does it link to a description of an agent? | 314 | 0 | 0 | 686 | 103 |
| Are candidate interfaces on this site or elsewhere? | 314 | 0 | 0 | 686 | 103 |
| Is there a verified, advertised API description? | 314 | 0 | 0 | 686 | 103 |
| Which methods and sign-in requirements does it declare? | 0 | 0 | 314 | 686 | 0 |
| Is a machine-readable search description advertised? | 319 | 0 | 0 | 681 | 105 |
| Can software find a feed of updates? | 319 | 0 | 0 | 681 | 105 |
| Do public domain records suggest a TollBit gateway? | 505 | 0 | 0 | 495 | — |

## Request and delivery

| Question | Measured | Partial | N/A | Other gaps | Second page¹ |
| --- | ---: | ---: | ---: | ---: | ---: |
| What response did our page request receive? | 423 | 0 | 0 | 577 | 107 |
| Did a header explicitly challenge our client? | 522 | 0 | 0 | 478 | 107 |
| Was the page request rate-limited? | 423 | 0 | 0 | 577 | 107 |
| Which bot-management services left cookie clues? | 522 | 0 | 0 | 478 | 107 |
| Which delivery networks left header clues? | 522 | 0 | 0 | 478 | 107 |

¹ Checks completed at the selected second URL, where available. These overlap the domain results; do not add the columns.
