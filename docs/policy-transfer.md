# Transfer test: scope and exceptions in unfamiliar policies

This is the **blinded v4/v5** benchmark. The [subsequent seven-operator v6 test and exact-sentence checks](publisher-validation.md) are reported separately; they do not replace the scores below.

**Neither field passed the final archive gate.** On the twelve untouched reserve operators, the locked v5 rules matched **9/11 scraping** judgments and **8/11 AI** judgments against the frozen key. An independently identified error in that key changes the AI sensitivity result to **7/11**, not the denominator or any classifier output. The sample was selected to stress scope and exceptions, not to estimate accuracy across the web. A negative result means no explicit signal was found; it does not establish permission.

| Final blind reserve, v5 | Scraping | AI, frozen key | AI, after independent label audit |
| --- | ---: | ---: | ---: |
| Scored / submitted | 11 / 12 | 11 / 12 | 11 / 12 |
| Correct restriction and scope on a reference passage | 5 / 7 | 1 / 4 | 1 / 5 |
| Correct abstentions | 4 / 4 | 7 / 7 | 6 / 6 |
| Passage-supported, both qualifier directions | **9 / 11** | **8 / 11** | **7 / 11** |
| Whole-document agreement | 10 / 11 | 8 / 11 | 7 / 11 |
| False positives / unscored | 0 / 1 | 0 / 1 | 0 / 1 |

- **Scraping:** Unsplash's qualified ban exempts its compliant API, browser and operator app; v5 emitted no restriction. Auction.com bars automated access while allowing people to access public pages manually. The full document produced both plain and qualified declarations. On the labeled passage only a qualified rule matched, even though its carve-out is for **manual**, not automated, access. This explains the full-document/strict difference; the older, one-direction passage metric would count **10/11**, not 9/11.
- **AI:** v5 missed Unsplash’s ban on using images in ML/AI datasets, Fandom’s written-consent requirement for training with its content, and Crunchbase’s prohibition on training or allowing others to train models with its content. Business Insider's express restriction was detected. Both supplemental grant excerpts again correctly abstained. Books-A-Million’s privacy and SMS terms were inapplicable on both fields; their raw `no_evidence` results earn no credit.
- **Reference error and sensitivity:** a second project AI reader, with only [three reserve filenames](../validation/policy-transfer-reserve-second-reading.json), agreed on 5/6 presence decisions; all three shared positives included overlapping source lines. Both distinguished the Unsplash API exception and separate data offering, and both abstained on the Service NSW website terms. On Edpuzzle the first reader rightly identified line 249 as an **operator** training license, but missed a different provision: lines 226 and 254 prohibit teachers or their institutions from using Teacher Assist or its output to develop competing foundation or other large-scale models. The scanner also returned `no_evidence`. Thus a frozen correct abstention becomes a false negative in the [post-score audit](../validation/policy-transfer-reserve-audit.json): AI **7/11**, comprising **1/5** positive and **6/6** negative decisions. The second reader worked before predictions; the comparison and sensitivity calculation were made after scoring. Neither is expert human adjudication or a basis for tuning the reserve.
- **Live check, separate denominator:** the [two-site HTML check](policy-html-pilot.md) made three HTTP attempts. The reachable grant-bearing policy yielded **2/2** correct abstentions; on the restrictive site, TLS failed at robots.txt, so there was no policy GET, no substitution and no score. These cases do not add to the archive counts.

The [frozen reserve manifest](../validation/policy-transfer-reserve.json) and [immutable v5 scored receipt](../validation/results-2026-12-01-policy-transfer-reserve.json) are separate from the [opened-primary v5 development replay](../validation/results-2026-12-01-policy-repair-v5.json), which matched 10/11 scraping and 10/10 AI reference passages. That replay tested the repair on known cases; the reserve tests transfer to new ones. No tuning followed the reserve evaluation.

## Earlier blind wave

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

ArtStation’s scraping result deserves a separate qualification: the **full document did report a qualified restriction**. Neither frozen window reproduced that rule. The list introducer is at line 356; the chosen windows at 370–382 and 400–402 include collection and its exceptions but omit that governing line. In a separate **post-score diagnostic**, v4 at `bcdef51` returned no scraping evidence for 370–382 alone; expanded windows 356–382 and 356–402 each reproduced a qualified declaration alongside an unqualified one. That is evidence of a reference-boundary problem, **not** of a full-document scraping miss. The preregistered windows and **7/11** passage score remain unchanged.

**Independent reading.** A [second project AI reader](../validation/policy-scope-second-reading.json) received only three member names, not the first reader’s labels or any predictions. The two readers agreed on all **5/5 comparable binary decisions**, including overlapping lines on all four positives. Both distinguished ArtStation creators’ choices from Epic’s own promise; both attributed the Rumble training grant to Rumble and its licensees, not ordinary readers. Both also identified Blu-ray.com’s general crawl restriction and search-bot, RSS and limited manual exceptions. For the sixth judgment the first reviewer left Blu-ray.com’s AI field unscored because the rule specifically addresses *AI crawlers*, while the second saw no *downstream training* restriction: similar reading, different applicability, not a sixth agreement. Rumble’s systematic-retrieval clause (line 43) was additional supporting evidence from the second reader. Neither reviewer was a human expert.

The [ArtStation operator’s 2022 notice](https://magazine.artstation.com/2022/12/noli-tag/) corroborates the tagged-work condition in the archive. A [later September 2026 operator update](https://magazine.artstation.com/2026/09/ai-updates-from-artstation/) announced default NoAI tagging including existing work. The later default is not the archive’s opt-in workflow; neither document measures whether AI providers obey it. The second unscored primary document was Serebii.net’s forum/submission terms, not a policy for using its public reference material. These outputs are retained, not scored as negatives.

**Protocol.** The [two hash commitments](../validation/policy-transfer-commitments.json) were made at **2026-12-01 06:08:56 UTC**, before predictions, and recorded in revision `356b77e`. Each panel contains twelve distinct operators. We compared earlier full-document and historical excerpt panels, live cases, named corporate/brand aliases and exact text hashes, plus structured source/subject fields in 179 historical project JSONs and 616 local records; no operator appeared in both waves. Reuse of common legal phrases is possible; this is not a beneficial-ownership audit. Both later live sites, content.piyushc.com and passary.com, are disjoint. No publisher was contacted for this archive test.

The [pinned ScrapeBench corpus](https://huggingface.co/datasets/josephimperial/ScrapeBench/blob/3f605d1a50f273173eb6206ecbec9417d784c644/README.md) has original publisher text but not original HTML. Its coarse terms-only scraping labels were model-produced with partial, non-itemized human auditing; there is no external AI-use label. Project references were determined from each operator’s complete wording, before predictions, with activity, permission, actor, material and unknowns in the manifest. Positive references are not claims that the whole website is banned. Negative means no explicit reader-facing restriction found in **this text**, not a grant. The pre-existing PLOS article-mining and DeepSeek model-distillation grant excerpts both correctly abstained; neither is a fresh full-document observation or a general license over website data.

**Reproduce.** The [primary manifest](../validation/policy-transfer-primary.json) includes member hashes, source URLs, version dates when known, and passage locators. The [v4 receipt](../validation/results-2026-12-01-policy-transfer-primary.json) records observed rule IDs/qualification and includes each unscored input. Replays use unmodified full UTF-8 text returned from a deterministic mock linked policy, with a synthetic index and robots response. Same-rule agreement on an isolated passage does not establish that the full-document hit originated at those exact character offsets. Unlike the earlier loose metric, an invented qualification on an unconditional restriction counts as a disagreement here; the raw historical count is retained for comparison. No primary score changed for that reason.

```sh
python scripts/replay_policy_transfer.py --archive /path/to/tos.zip \
  --panel validation/policy-transfer-primary.json \
  --lock-signals f538725ff9fdfcd3b43a9157af8367cc1554e1297834c5cb9dfa771dbed194a9 \
  --lock-clauses f48685550e0dab59f69cdbd0d7f6b6813540dba41a947f696f8f22f62491c785 \
  --output /path/to/new-primary.json
```

On a public checkout, the pinned ZIP and repository suffice for all panel scores and the model-license excerpt. A clean export of the v4 rules and public inputs reproduced all 12 case records and both summary objects exactly. The command omits the private historical PLOS excerpt, explicitly marking that **supplemental control not rerun**. To reproduce both historical grant checks, optionally supply `--prior-plos /path/to/plos-tdm.html`; the fixture must match its original checksum. The public-only run cannot claim the missing control passed.

Use rule revision `f66ff70` for v4 with the current optional-control harness; the original, both-controls harness at `bcdef51` is pinned in the saved receipt. The optional-control change does not alter cohort scores. Primary result SHA-256: `e9c1cab933e6fba65c5bfb58436231970ec86819b1b7aec6ffcddfbbfbcf1e11`. Never pool this result with subsequent scores on repaired code.

For the final reserve use rule revision `5d1185f`, replace the panel with `validation/policy-transfer-reserve.json` and the clauses lock with `6349ac583f148381d8ace60a2f1f64d57ac3e34cb72a106d1cb361a3464bc8ab`; the signals lock is unchanged. Reserve result SHA-256: `883b974b2193c3c0b46a64670697e6c018c8cf5f296d42529cabb45508e382eb`.
