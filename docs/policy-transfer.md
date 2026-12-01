# Transfer test: scope and exceptions in unfamiliar policies

On the first twelve unseen operators, v4 matched **7/11 scraping** and **6/10 AI** judgments on the frozen passages. The AI system found the topic in one of the four positive cases but did not capture its creator-tag condition. Both fields correctly abstained on every scored negative, and neither met the prespecified no-known-miss gate. These are tests of language in particular versions of documents, not judgments of law, site-wide permission or technical enforcement.

| First blind wave, v4 | Scraping | AI use |
| --- | ---: | ---: |
| Comparable / submitted | 11 / 12 | 10 / 12 |
| Correct restriction **and** scope on a reference passage | 3 / 7 | 0 / 4 |
| Correct abstentions | 4 / 4 | 6 / 6 |
| Whole document / passage-supported matches | 8 / 11 · 7 / 11 | 6 / 10 · 6 / 10 |
| Outright misses / lost qualifiers / document-only hits | 2 / 1 / 1 | 3 / 1 / 0 |
| False positives / unscored | 0 / 1 | 0 / 2 |

**What failed.** The scanner missed Coursera’s consent heading governing *both* scraping and model training, and Rate Your Music’s restrictions on collection through non-offered means and on training with downloadable material. Bandsintown’s automation ban was seen without its exception for authorized data applications. Genius’s AI clause was missed. ArtStation’s restriction on AI use of tagged works was reported without the tag condition.

ArtStation’s scraping result deserves a separate qualification: the **full document did report a qualified restriction**. Neither frozen window reproduced that rule. The list introducer is at line 356; the chosen windows at 370–382 and 400–402 include collection and its exceptions but omit that governing line. This is a real limitation of the passage diagnostic, **not** evidence that the full-document detector missed the ban. The labels, windows and count remain unchanged.

**Independent reading.** A [second project AI reader](../validation/policy-scope-second-reading.json) received only three member names, not the first reader’s labels or any predictions. The two readers agreed on all **5/5 comparable binary decisions**, including overlapping lines on all four positives. Both distinguished ArtStation creators’ choices from Epic’s own promise; both attributed the Rumble training grant to Rumble and its licensees, not ordinary readers. Both also identified Blu-ray.com’s general crawl restriction and search-bot, RSS and limited manual exceptions. For the sixth judgment the first reviewer left Blu-ray.com’s AI field unscored because the rule specifically addresses *AI crawlers*, while the second saw no *downstream training* restriction: similar reading, different applicability, not a sixth agreement. Rumble’s systematic-retrieval clause (line 43) was additional supporting evidence from the second reader. Neither reviewer was a human expert.

The [ArtStation operator’s 2022 notice](https://magazine.artstation.com/2022/12/noli-tag/) corroborates the tagged-work condition in the archive. A [later September 2026 operator update](https://magazine.artstation.com/2026/09/ai-updates-from-artstation/) announced default NoAI tagging including existing work. The later default is not the archive’s opt-in workflow; neither document measures whether AI providers obey it. The second unscored primary document was Serebii.net’s forum/submission terms, not a policy for using its public reference material. These outputs are retained, not scored as negatives.

**Protocol.** The [two hash commitments](../validation/policy-transfer-commitments.json) were made at **2026-12-01 06:08:56 UTC**, before predictions, and recorded in revision `356b77e`. Each panel contains twelve distinct operators. We compared earlier full-document and historical excerpt panels, live cases, named corporate/brand aliases and exact text hashes, plus structured source/subject fields in 179 historical project JSONs and 616 local records; no operator appeared in both waves. Reuse of common legal phrases is possible; this is not a beneficial-ownership audit. Both later live sites, content.piyushc.com and passary.com, are disjoint. No publisher was contacted for this archive test.

The [pinned ScrapeBench corpus](https://huggingface.co/datasets/josephimperial/ScrapeBench/blob/3f605d1a50f273173eb6206ecbec9417d784c644/README.md) has original publisher text but not original HTML. Its coarse terms-only scraping labels were model-produced with partial, non-itemized human auditing; there is no external AI-use label. Project references were determined from each operator’s complete wording, before predictions, with activity, permission, actor, material and unknowns in the manifest. Positive references are not claims that the whole website is banned. Negative means no explicit reader-facing restriction found in **this text**, not a grant. The pre-existing PLOS article-mining and DeepSeek model-distillation grant excerpts both correctly abstained; neither is a fresh full-document observation or a general license over website data.

**Reproduce.** The [primary manifest](../validation/policy-transfer-primary.json) includes member hashes, source URLs, version dates when known, and passage locators. The [v4 receipt](../validation/results-2026-12-01-policy-transfer-primary.json) records observed rule IDs/qualification and includes each unscored input. Replays use unmodified full UTF-8 text returned from a deterministic mock linked policy, with a synthetic index and robots response. Same-rule agreement on an isolated passage does not establish that the full-document hit originated at those exact character offsets. Unlike the earlier loose metric, an invented qualification on an unconditional restriction counts as a disagreement here; the raw historical count is retained for comparison. No primary score changed for that reason.

```sh
python scripts/replay_policy_transfer.py --archive /path/to/tos.zip \
  --panel validation/policy-transfer-primary.json \
  --prior-plos data/validation/publisher-policy-clause-inputs/plos-tdm.html \
  --lock-signals f538725ff9fdfcd3b43a9157af8367cc1554e1297834c5cb9dfa771dbed194a9 \
  --lock-clauses f48685550e0dab59f69cdbd0d7f6b6813540dba41a947f696f8f22f62491c785 \
  --output /path/to/new-primary.json
```

Use rule revision `f66ff70` for v4 and the harness revision with the hashes in the receipt. Primary result SHA-256: `e9c1cab933e6fba65c5bfb58436231970ec86819b1b7aec6ffcddfbbfbcf1e11`. Never pool this result with subsequent scores on repaired code.
