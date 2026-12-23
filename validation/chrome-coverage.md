# Chrome panel · first wave

[Updated coverage after recovery and browser comparisons](chrome-update.md)

**0 of 1,000 domains** have answers to every applicable access check. Our observations answer **11,102 of 36,205 applicable or unresolved questions (30.7%)**. Another 795 do not apply.

- **539** have at least one project finding.
- **271** have only dated Common Crawl evidence.
- **190** have neither. For 42 of these, the archive lists an HTTP status but has no usable measurement.

Archives add dated evidence for 4,642 domain-question pairs. The observer and date differ. These do not fill current gaps or establish access today.

[All 37 checks](chrome-37.md) · [Methods and reproduction](../docs/pilot.md)

## What we know without visiting the websites

| Reference information | Domains | What it means |
| --- | ---: | --- |
| Domain ending | 1,000 | Registry type and public suffix, e.g. .co.uk. |
| Country tied to the ending | 398 | Not owner or server location. |
| Chrome popularity band | 1,000 | November 2026 bucket, not visits. |
| Tranco rank | 957 | Exact name in the PY4VJ million. |
| Likely function | 448 | What the site does, e.g. commerce. |
| Likely topic | 610 | What the site covers, e.g. health. |
| Both labels | 425 | 9 reviewed pairs; the rest provisional. |
| Corpus counts | 75 | Published subsets or samples, not model use. |

Radar returned categories for 0 of 50 checked names. Sources disagreed on 78 sites. For 14, equally ranked sources disagreed, so the disputed field stays blank. None of this context counts as an access check.

## What prevented an answer?

On 52 sites the only remaining gaps concern the browser. On 204 more they concern the browser and article selection or extraction. Each unresolved check appears once; domains can have several gaps.

| First missing piece | Domains | Checks |
| --- | ---: | ---: |
| First-wave screening. Topic alone no longer excludes a site. | 448 | 16,576 |
| Rules unavailable or unclear. A refusal here is not a page refusal. | 104 | 3,474 |
| No usable page. Preserve any block, challenge or response we did see. | 83 | 2,095 |
| Offline browser or paragraph comparison incomplete. Check saved assets. | 319 | 1,240 |
| Unfollowed redirect. Review the destination and its separate rules. | 34 | 850 |
| No matching visit or an interrupted claim. See the recovery pass. | 12 | 444 |
| No comparable article or path. Review page selection and content extraction. | 255 | 284 |
| Incomplete or ambiguous evidence. Inspect the saved input or declaration. | 44 | 105 |
| No usable public domain lookup. Do not contact the gateway. | 35 | 35 |
| **All unresolved** | **1,000** | **25,103** |

## How much does the archive add?

Each row counts a domain once. Historical means we have an older answer but no project measurement for that particular question. These counts overlap across rows.

| Question | Project | Historical only | Neither |
| --- | ---: | ---: | ---: |
| **Readers** | | | |
| Is there text outside scripts, or just an empty shell? | 312 | 166 | 522 |
| Does the page show a payment clue? | 319 | 173 | 508 |
| Did we receive a sign-in requirement? | 320 | 173 | 507 |
| Does the publisher explicitly require a subscription? | 289 | 164 | 547 |
| How much article prose arrived, with what notices? | 64 | 3 | 933 |
| Is there consent software in the page? | 319 | 173 | 508 |
| Which sign-in, payment, consent or CAPTCHA elements appeared? | 0 | 0 | 1000 |
| Did comparable paragraphs change when rendered? | 0 | 0 | 1000 |
| **Crawlers** | | | |
| Which bots are excluded, grouped by purpose? | 438 | 300 | 262 |
| What applies to named bots and everyone else? | 438 | 300 | 262 |
| Do rules change between the landing page and the work? | 125 | 0 | 875 |
| Which kinds of bots does the publisher name? | 438 | 300 | 262 |
| Does the page restrict indexing, previews or AI use? | 319 | 173 | 508 |
| Does the publisher request a slower crawl? | 438 | 300 | 262 |
| Does the publisher point crawlers to a site map? | 438 | 300 | 262 |
| **Reuse** | | | |
| What does the rules file say about AI training and use? | 438 | 300 | 262 |
| Are there machine-readable license, reuse or price clues? | 324 | 26 | 650 |
| Does this page explicitly link or declare a license? | 289 | 164 | 547 |
| **Assistants and tools** | | | |
| Are guides, formats, skills or sign-in routes advertised? | 312 | 170 | 518 |
| Are there forms explicitly described as tools for an assistant? | 317 | 170 | 513 |
| Did any tool register in our browser replay? | 18 | 0 | 982 |
| Do tool names suggest reading, searching, asking or acting? | 18 | 0 | 982 |
| Do tool forms request automatic submission? | 1 | 0 | 999 |
| Does inline code reference the browser tool interface? | 317 | 170 | 513 |
| Does this page link to a possible MCP resource? | 314 | 171 | 515 |
| Does it link to a description of an agent? | 314 | 171 | 515 |
| Are candidate interfaces on this site or elsewhere? | 314 | 171 | 515 |
| Is there a verified, advertised API description? | 314 | 171 | 515 |
| Which methods and sign-in requirements does it declare? | 0 | 0 | 1000 |
| Is a machine-readable search description advertised? | 319 | 173 | 508 |
| Can software find a feed of updates? | 319 | 173 | 508 |
| Do public domain records suggest a TollBit gateway? | 505 | 0 | 495 |
| **Request and delivery** | | | |
| What response did our page request receive? | 423 | 0 | 577 |
| Did a header explicitly challenge our client? | 522 | 0 | 478 |
| Was the page request rate-limited? | 423 | 0 | 577 |
| Which bot-management services left cookie clues? | 522 | 14 | 464 |
| Which delivery networks left header clues? | 522 | 73 | 405 |

Neither includes not-applicable cases. See the [status table](chrome-37.md) for the breakdown. A measured result can be a completed check that found no clue.
