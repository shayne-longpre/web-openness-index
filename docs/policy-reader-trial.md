# Does reading a passage help?

**Test an AI-training fallback; keep the existing scraping reader.** This is an offline experiment, not a change to the live scanner. Both readers see the same archived bytes. Neither can decide what a contract legally permits.

The production reader recognizes known ways of stating a restriction. The alternative looks for four parts of a clause: **who**, **what activity**, **whose material**, and **under what condition**. A short heading can govern a list, but an exception in one item does not govern its neighbors. The reader keeps a passage digest and the positions of the words it used; an implied visitor is labeled as inferred in the private reading and has no source offset. It returns individual clauses, not a single permission for the whole site. No model, external API or extra requests are needed.

### Development results: 26 already-seen publishers

| Reader | Scraping restrictions found | AI restrictions found |
| --- | ---: | ---: |
| Production | 12/16 | 8/12 |
| Passage reader alone | 3/16 | 5/12 |
| Production, then passage reader if nothing was found | 14/16 | 12/12 |

All three left the seven scraping and eleven AI controls unflagged. All twelve AI positives in the combined result cited the same passage when read in the full document and in isolation. Silence is not permission. [Results by panel, reader, conditions and exact passage matches](../validation/passage-reader-development.json).

The list handling transferred between British Airways and Academia.edu: the permission requirement in an earlier item is not part of a later ban on training. We did not add rules for two outliers. Kompas has a translated introduction that combines unlawful use, written consent and an indexing carve-out. The Library of Congress archive contains a subscriber contract whose server-burden example crosses a broken list boundary. Treating either as a simple, site-wide ban would lose the point of the clause.

Across six older panels the selected AI fallback introduced no new disagreements with the frozen keys. One old discrepancy remains: the original Edpuzzle label omitted a visitor restriction; the [published audit](../validation/policy-transfer-reserve-audit.json) records it separately. The reader also preserves all seven original-document regression cases in [the tests](../tests/test_priority_witnesses.py).

**Selected HTML, replay only.** Mindwell and Repit still match their four exact labeled passages. On [The GTM Directory](https://thegtmdirectory.com/ai-policy) the alternative located both the named training exception and the rate condition for bulk scraping. Only the AI fallback was selected, so the finalist **still misses GTM scraping**. Please Scrape This Site’s FAQ was robots-disallowed and neither reader was credited. [Checks on the original private inputs](../tests/test_policy_passages.py) · [original live receipts](../validation/receipts-permission-first-live.json).

For an unseen comparison, choose the reader **before** scoring: `--reader ai-fallback` runs production scraping and the AI-only fallback once using the same archive scoring criteria. Unseen results and human adjudication, not this development table, determine whether anything is Ready.

**Can a model help a reviewer?** In a separate [nine-document development trial](../validation/passage-model-dev.json), a model read the original archive without the saved labels or scanner output. It supplied the expected type and overlapping source lines for all 10 comparable restrictions. Of five control labels, four matched exactly; at Minnesota State it distinguished an operator’s own collection from visitor scraping where the reference said no explicit rule. It also gave a qualified answer on Celebrity Net Worth, which the reference excludes as conflicting. This is one in-session reading on previously studied sites, not a deployable classifier, a human judgment, or a result on the sealed release test. It supports trying **model-proposed citations for human review** on genuinely new documents, not silently replacing the live scanner.
