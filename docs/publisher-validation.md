# Six priority signals: what passed, what remains?

**Five of the ten priority signals are Ready:** named bot purposes, explicit login gates, declared licenses, linked JSON API descriptions and the bounded browser comparison. The other five still lack evidence or miss labeled cases. This is a test of the collector, not a survey of how many websites are open.

| Question | What now works | What would finish the check? |
| --- | --- | --- |
| Must a reader pay? | Hearst shows an exhausted paid offer on an article. [Offline tests of published wording](operator-evidence-crosschecks.md) repaired two price formats; free-registration and paid-only notices stayed distinct. | Current, labeled HTML for an exhausted paid article, a hard wall and a free control. The published designs are not original article responses or a test of quota enforcement. |
| Do the terms restrict AI use? | On nine comparable held-out [full policy texts](full-policy-benchmark.md), five AI decisions matched: two detected restrictions and three correct abstentions. | Four actual restrictions were missed. Check actor, use and exceptions on a fresh operator panel after repairs. |
| Do the terms restrict scraping? | On the same [policy benchmark](full-policy-benchmark.md) six of nine whole-document scraping decisions matched, but only five could also be supported against the labeled clauses or the absence of one. | The detector missed three restrictions; one document-level hit did not reproduce on its labeled clause. Test the eventual repair on unseen policies. |
| Does the browser get different article text? | **Ready, scoped.** In [McHorse’s essay](article-prose-confirmation.md), the predicted explanation left the article paragraphs and a neighboring passage stayed. Other articles supply unchanged controls. | The verdict describes only the two captures. [Nicky Case’s essay](article-prose-pilot.md) did not collapse as predicted when a script dependency was blocked. Unknown is not unchanged. |
| Does the work declare a subscription? | One publisher explicitly declared true and false on separate works. The parser now also reads a historical spelling of false. [Current vs. archived checks](readiness-subscription.md) | Another current implementation with explicit declarations, including a structured subscription object. A video playing, or lacking a price, does not answer this question. |
| Was this response challenged? | Published AWS action responses and a live Cloudflare pair support specific markers. Another [AWS example with ordinary headers](operator-evidence-crosschecks.md) compares them with a **block**, not a challenge. | An inspectable, ordinary response from the same deployment as the published CAPTCHA or Challenge. The [published 200](provider-coverage.md#aws-captcha-one-published-response-not-a-complete-pair) collapses its header panel. |

## The one-cent repair, without paying

The original pilot went from [5/6](../validation/results-2026-11-30-publisher.json) to [6/6](../validation/results-2026-11-30-purchase-repair.json) on the *same* six labels and saved responses. Paperwall now registers as a single purchase, not a subscription. No site was revisited for that score.

On a [new panel](../validation/results-2026-11-30-purchase-holdout.json), the Nano publisher’s [separate price list in source](https://github.com/nano133-com/nano-unlock-next/blob/17ecba3d9184b88737f1dbefdfac94f904559e96/template/content/posts.tsx) identified a one-cent recipe and a free story about prices. Both matched. The Manchester Mill article matched its subscriber notice. The crawler could not establish permission for CrawlerToll or a connection to checkout402; neither article was requested.

A separate [newspaper pair](../validation/results-2026-11-30-newspaper-pair.json) tested a more ambiguous case. An [interviewee’s 2024 write-up](https://www.hollandlawfirm.com/peter-holland-the-daily-record/) says the linked Daily Record story required a subscription. Today’s complete HTML supplied no unambiguous paid notice. That is a disagreement with a dated label, not proof the story is free today. The interviewee’s own page was truncated. Across the two fresh panels: **3 agreements, 1 historical-label disagreement, 3 unavailable**. The marker replays above are not additional websites.

An [archived print capture from Indianapolis Business Journal](https://scholarworks.indianapolis.iu.edu/server/api/core/bitstreams/430b4353-82a4-4fd6-b156-af062c23e93b/content) shows an exhausted free allowance on page 2 (January 2016). It is a useful reference, not a collector success: print also includes article text and does not preserve the interactive HTML. We did not run down a reader’s allowance to manufacture a test.

## Did the BBC repair generalize?

The original BBC example now matches: the permission requirement is in the heading, the AI use in the list. On a first unseen panel the collector missed all three comparable explicit AI restrictions and all four scraping restrictions. After improving it, those same excerpts became **development cases**, not another validation set.

On a [second, disjoint panel](../validation/results-2026-11-30-policy-second-holdout.json), the revised collector matched **1/3 AI restrictions** (Penguin; not Elsevier or Wiley) and **1/4 comparable scraping restrictions** (Turnitin; not Huawei, Nextcloud or Kickstarter). Two other scraping examples were not comparable. These are comparisons against labels on published passages, not live crawls of nine full policies or population accuracy estimates. The [policy report](readiness-policy-holdout.md) preserves both waves.

## Traffic

**Latest:** two direct requests (robots and article) and two browser requests (article and script), all to one publisher for the browser comparison. The full-policy and operator-artifact replays made no live publisher requests. Source research is separate.

**Meter and prose follow-up:** 10 direct HTTP attempts and 9 first-party browser requests across four publishers. No retries, interactions, sign-ins or quota consumption. The [meter](exhausted-meter.md) and [prose](article-prose-pilot.md) reports separate fresh visits from replays. The counts below belong to the *preceding* pilot.

Production checks used **24 direct HTTP attempts and 4 first-party browser requests**: [13 direct for paid pages](../validation/purchase-followup-receipts.json), [4 direct for policies](../validation/policy-holdout-traffic.json), [3 direct for subscription declarations](../validation/subscription-followup-receipts.json), and [4 direct plus 4 browser for article text](../validation/browser-article-receipts.json). No retries, login, purchases or challenge interactions. Published-source research, local tests and replays are separate. No raw publisher pages, cookies or paid text are distributed here.
