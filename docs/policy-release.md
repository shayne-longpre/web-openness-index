# Can the scanner read a new publisher’s policy?

**Not reliably enough to call either policy signal Ready.** For example, both independent readers found AI-use restrictions at Sporting News and France 24. The finalist missed both. Silence from this reader is not permission to train.

| How we score the 30 unseen documents | Scraping | AI training |
| --- | ---: | ---: |
| Restrictions found where readers agreed | 8 / 17 | 5 / 13 |
| Controls correctly left unflagged where readers agreed | 10 / 10 | 16 / 16 |
| Disputed judgments, excluded above | 3 | 1 |
| Matches against the first frozen answer key, including controls | 21 / 30 | 21 / 30 |

**Readers and evidence.** Two project AI readers independently examined all 30 archive documents (60 decisions each); neither saw predictions or the other key. Agreements are not human judgments. A restriction must appear under the expected condition in both the full document and the labeled passage. Of the eight scraping matches, three reproduced an identical passage hash; all five AI matches did. Two of the four disagreements are about whether the text regulates a different actor; the other two could change whether a restriction exists. At Cleveland Clinic, the AI result is a false positive against the frozen first reading but the second reader labels a conditional restriction. We did not pick the reading friendliest to the scanner.

**The experiment.** We froze the [release criteria](../validation/policy-release-protocol.md), the [primary labels](../validation/release-policy-panel.json) and the [second reading](../validation/release-policy-second-reading.json) before scoring. On 26 previously studied documents, an offline passage reader used *only as a fallback* lifted AI restrictions found from 8/12 to 12/12, preserving all 11 controls. The [selected finalist](../validation/policy-release-finalist.json) therefore kept production scraping and supplemented only AI. It did not transfer well enough to ship. The first replay attempt stopped before scoring because its mock transport treated a URL fragment as part of an HTTP request; fixing that transport bug changed neither reader nor answer key.

**Finding a policy and reading it are separate tests.** The release replay supplies a link to the complete archived document; it tests reading, *not* the chance of discovering that link on a real homepage. On the earlier [two-site live run](../validation/receipts-permission-first-live.json), one policy arrived complete and the other was robots-disallowed. Only the first can test interpretation. Across the two sites there were two real page-level misses, not four negatives. The finalist subsequently found the first site's named AI exception on saved HTML; there was no second live success.

[Per-document predictions](../validation/results-policy-release.json) · [First two readings compared](../validation/policy-release-agreement.json) · [Archived source and four document hashes](../validation/policy-release-human-review.json) · [Development and HTML replay](policy-reader-trial.md).

### What the four disputed documents actually say

A third AI reader received only the blank form and pinned archive, not earlier labels or predictions. We checked its source references against the same bytes. This is a post-test explanation, **not** human adjudication, a new crawl, or a change to the scores above. Lines are counted with Python’s `splitlines()`.

| Archived document | Source-based reading |
| --- | --- |
| Cleveland Clinic, AI (lines 11, 15, 26–29) | The terms expressly restrict using the services to train or fine-tune a model, unless the Clinic expressly permits it in a negotiated agreement. The first answer key missed this clause. The scanner flagged a condition, but its saved result has no exact passage hash: not a verified passage match. |
| Dayforce, scraping (lines 19–32) | Dayforce describes collecting applicants’ information. That is the **publisher** collecting, not a rule restricting **visitors** who collect site content. No visitor restriction established; no grant either. |
| Municipal Online Payments, scraping (lines 6–19, 22–25) | The service describes collecting user and browser information. Its security requirement concerns payments, not scraping. Same classification as Dayforce. |
| Behind the Name, scraping (lines 6, 20–21) | It restricts extracting significant portions of site files for use in other apps, without specifying manual or automated extraction. Its written-permission rule is about **redistribution**. Record the limited extraction rule; leave the broader automated-scraping label unresolved. |

**Next decision:** evaluate model-suggested citations by replaying the cited passage and its governing context on separate documents. Do not substitute model agreement for a source. The development trial found all ten comparable restrictions on nine opened documents, but also assigned a verdict to a disputed policy. Keep “not established,” “document unavailable” and “confirmed grant” distinct.
