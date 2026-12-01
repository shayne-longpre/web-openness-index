# Six priority signals: what changed on November 30?

**Four of the ten priority signals are Ready.** They measure named bot purposes, explicit login gates, declared licenses and linked JSON API descriptions. None of the six below yet meets the [same standard](validation.md). This is a test of the collector, not a survey of how many websites are open.

| Question | What now works | What would finish the check? |
| --- | --- | --- |
| Must a reader pay? | The scanner distinguished one-time purchases from subscriptions. It now recognizes [a publisher’s exhausted-meter landing page](exhausted-meter.md) without flagging a help page that quotes the limit. | A current hard wall on an independently labeled work, and another publisher’s real exhausted state on an article. A notice does not prove what payment unlocks. |
| Do the terms restrict AI use? | The BBC’s permission heading now applies to the relevant list. [Policy results](readiness-policy-holdout.md) distinguish the repair from tests on unseen operators. | Reliably tie the actor, prohibited use and exceptions together in held-out policies, including a full document. |
| Do the terms restrict scraping? | The collector now handles numbered conditions and tool lists. It finds the ban in the full Craigslist response that the earlier version missed. | Preserve research and written-permission exceptions on unrelated documents; verify transfer from reviewed excerpts to whole policies. |
| Does the browser get different article text? | In [two published posts](article-prose-pilot.md), Chromium inserted the author’s weekday greeting on one; its capped visit left the other’s expandable prose in place. The latter disagreed with our prediction. | Confirm another independently labeled change inside an explicit article under normal scanner limits. A main region is distinct from an article, and unchanged paragraphs in a restricted browser do not establish unrestricted readability. |
| Does the work declare a subscription? | One publisher explicitly declared true and false on separate works. The parser now also reads a historical spelling of false. [Current vs. archived checks](readiness-subscription.md) | Another current implementation with explicit declarations, including a structured subscription object. A video playing, or lacking a price, does not answer this question. |
| Was this response challenged? | Real, published AWS action responses and a live Cloudflare pair support specific markers. [Three ordinary captures](../validation/results-2026-11-30-challenge-controls.json) had none. Competing provider markers now leave the single attribution unknown. | An AWS operator’s ordinary response with inspectable headers paired with its labeled challenge response. The [published 200](provider-coverage.md#aws-captcha-one-published-response-not-a-complete-pair) rules out the documented AWS action/status pairs; its collapsed header panel cannot label other providers. |

## The one-cent repair, without paying

The original pilot went from [5/6](../validation/results-2026-11-30-publisher.json) to [6/6](../validation/results-2026-11-30-purchase-repair.json) on the *same* six labels and saved responses. Paperwall now registers as a single purchase, not a subscription. No site was revisited for that score.

On a [new panel](../validation/results-2026-11-30-purchase-holdout.json), the Nano publisher’s [separate price list in source](https://github.com/nano133-com/nano-unlock-next/blob/17ecba3d9184b88737f1dbefdfac94f904559e96/template/content/posts.tsx) identified a one-cent recipe and a free story about prices. Both matched. The Manchester Mill article matched its subscriber notice. The crawler could not establish permission for CrawlerToll or a connection to checkout402; neither article was requested.

A separate [newspaper pair](../validation/results-2026-11-30-newspaper-pair.json) tested a more ambiguous case. An [interviewee’s 2024 write-up](https://www.hollandlawfirm.com/peter-holland-the-daily-record/) says the linked Daily Record story required a subscription. Today’s complete HTML supplied no unambiguous paid notice. That is a disagreement with a dated label, not proof the story is free today. The interviewee’s own page was truncated. Across the two fresh panels: **3 agreements, 1 historical-label disagreement, 3 unavailable**. The marker replays above are not additional websites.

An [archived print capture from Indianapolis Business Journal](https://scholarworks.indianapolis.iu.edu/server/api/core/bitstreams/430b4353-82a4-4fd6-b156-af062c23e93b/content) shows an exhausted free allowance on page 2 (January 2016). It is a useful reference, not a collector success: print also includes article text and does not preserve the interactive HTML. We did not run down a reader’s allowance to manufacture a test.

## Did the BBC repair generalize?

The original BBC example now matches: the permission requirement is in the heading, the AI use in the list. On a first unseen panel the collector missed all three comparable explicit AI restrictions and all four scraping restrictions. After improving it, those same excerpts became **development cases**, not another validation set.

On a [second, disjoint panel](../validation/results-2026-11-30-policy-second-holdout.json), the revised collector matched **1/3 AI restrictions** (Penguin; not Elsevier or Wiley) and **1/4 comparable scraping restrictions** (Turnitin; not Huawei, Nextcloud or Kickstarter). Two other scraping examples were not comparable. These are comparisons against labels on published passages, not live crawls of nine full policies or population accuracy estimates. The [policy report](readiness-policy-holdout.md) preserves both waves.

## Traffic

**Meter and prose follow-up:** 10 direct HTTP attempts and 9 first-party browser requests across four publishers. No retries, interactions, sign-ins or quota consumption. The [meter](exhausted-meter.md) and [prose](article-prose-pilot.md) reports separate fresh visits from replays. The counts below belong to the *preceding* pilot.

Production checks used **24 direct HTTP attempts and 4 first-party browser requests**: [13 direct for paid pages](../validation/purchase-followup-receipts.json), [4 direct for policies](../validation/policy-holdout-traffic.json), [3 direct for subscription declarations](../validation/subscription-followup-receipts.json), and [4 direct plus 4 browser for article text](../validation/browser-article-receipts.json). No retries, login, purchases or challenge interactions. Published-source research, local tests and replays are separate. No raw publisher pages, cookies or paid text are distributed here.
