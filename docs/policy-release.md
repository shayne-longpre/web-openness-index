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

[Per-document predictions](../validation/results-policy-release.json) · [Reader comparison and disputes](../validation/policy-release-agreement.json) · [Blind human review form](../validation/policy-release-human-review.json) · [Development and HTML replay](policy-reader-trial.md). Give an adjudicator **only the blank form and the linked archive**, not the predictions or either reader’s answers.

**Next decision:** test model-suggested citations for reviewers, not another batch of hand-written phrases. The separate development trial found all ten comparable restrictions on nine opened documents, but also assigned a verdict to a disputed policy. For prevalence estimates, keep “not established,” “document unavailable” and “confirmed grant” distinct.
