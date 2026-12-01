# Blind full-policy benchmark: fresh operators

This is the record for versions 1–3. See the [next blinded test](policy-transfer.md) for the later repairs.

**Final decision: neither field met its preregistered Ready criterion.** On the last 12 unseen operators the locked v3 detector matched **9/10 comparable scraping documents** and **10/11 comparable AI documents**, both for the full document and on the labeled passage. It made no false-positive declarations but missed one explicit restriction in each field. A negative detector result therefore cannot be treated as evidence of permission. This tranche stopped at that predeclared test; there was no repair on its failures.

| Final blind test, v3 | Scraping | AI use |
| --- | ---: | ---: |
| Operators / comparable judgments | 12 / 10 | 12 / 11 |
| Explicit restrictions supported on the reference passage | 5 / 6 | 4 / 5 |
| Of those requiring a qualifier, detected with it | 3 / 4 | 2 / 3 |
| Correct abstentions on comparable negatives | 4 / 4 | 6 / 6 |
| False positives / outright misses / qualification-only misses | 0 / 1 / 0 | 0 / 1 / 0 |
| Unscored judgments | 2 | 1 |

The [final manifest](../validation/final-policy-panel.json) was frozen at **2026-12-01 05:33:37 UTC** after seeing v2's failures but before v3 predictions. It contains no operator shared with either prior panel or with the separate HTML tests, including the additional Artiga Partners confirmation. The [final immutable receipt](../validation/results-2026-12-01-final-policy-panel.json) records every result and the two rule hashes. Both separate grant controls also abstained on v3. No live publisher requests were used for these archived comparisons.

- **JSTOR Daily:** the magazine's policy prohibits activities such as automatically downloading/exporting its content **that may interfere with or burden servers** (lines 27–34). The restriction crosses archive line boundaries; v3 returned `no_evidence`. This is not a finding about institutional JSTOR databases.
- **SoundCloud:** one clause limits the operator's own use of uploaded content (line 217). The next expressly applies to **third parties as well**, requiring authorization from the applicable rights holders for AI use of separately delivered rights-holder content (218). V3 returned `no_evidence`. This is narrower than a blanket training ban and distinct from the uploader's permission to SoundCloud.
- **Unscored, not “correct negatives”:** Bored Panda's document concerns content submissions and contributor licensing rather than ordinary readers (both fields). DeviantArt warns that third parties might scrape works and disclaims guarantees of enforcement; whether it separately bans general scraping is ambiguous. All three raw judgments were `no_evidence` and none enters a denominator. DeviantArt's explicit restriction on unauthorized AI training **was** scored and detected. Bible Hub and itch.io restrict harvesting information about *other people*, not expressly automated collection of publisher material; negative on this specific question does not mean every kind of harvesting is allowed.
- **Outside corroboration, not blind human review:** after the expectations were frozen and before predictions, [Pexels’ separate operator FAQ](https://help.pexels.com/hc/en-us/articles/900005880463-What-are-the-Terms-and-Conditions) corroborated the restrictions for unauthorized automated collection and ML use, including an explicit-permission exception for its API. [The AI Rights Project’s independent DeviantArt report card](https://airightsproject.org/report-cards/deviantart/) identifies the creator-consent condition for AI datasets in the same policy section. It is an organization's published analysis, not proof of named human review of our precise archive version; its default-label summary does not prove technical enforcement or confer consent where a label is missing. No blinded second human coding is asserted for this cohort.

The source audit for this last set checked the original operator families and aliases plus the two newer panels, their exact source digests, and 156 historical and 595 local validation JSON documents. This was purposive coverage of distinct real operators, not a random sample. No pure full-document grant for the tested activities was established here. The previously declared PLOS article-mining and DeepSeek model-distillation excerpt checks are not added to the denominators.

### Earlier locks: how we got here

On the **second blind test, a six-operator reserve**, the repaired v2 detector matched **6/6 for scraping** and **5/6 for AI use**, including the preselected passages. The AI miss was a written-consent exception, not failure to notice the topic. Scraping passed this small archived-text transfer test, but the [separate genuine HTML test](../validation/receipts-2026-12-01-policy-html-pair.json) found that v2 also missed an explicit restriction on both fields on a complete policy page. The normal budgeted scan never fetched that linked document; a separate diagnostic did fetch it and still missed the clauses. Neither field was Ready on v2. None of these measures decides legal permission.

The **first** locked implementation matched **8/13 comparable documents for each field**. The identical totals hide a different result: it recognized four of nine qualified scraping restrictions, but **none of five explicit AI restrictions**. It correctly abstained on every primary negative, including an operator's own training provision. One additional document was inapplicable for both fields. Neither field passed that initial test.

| Initial blind panel, locked v1 | Scraping | AI use |
| --- | ---: | ---: |
| Complete archival documents / comparable documents | 14 / 13 | 14 / 13 |
| Restricted documents matched with the expected qualifier and passage | 4 / 9 | 0 / 5 |
| Correctly abstained on comparable negatives | 4 / 4 | 8 / 8 |
| Whole document matched | 8 / 13 | 8 / 13 |
| Same rule supported on both document and reference passage | 8 / 13 | 8 / 13 |
| False positives / outright misses / qualifier misses | 0 / 3 / 2 | 0 / 5 / 0 |

### What transferred after repair

| Second blind test: reserve, locked v2 | Scraping | AI use |
| --- | ---: | ---: |
| Complete and comparable documents | 6 | 6 |
| Explicit restrictions detected, disregarding exceptions | 4 / 4 | 4 / 4 |
| Correctly marked specifically qualified restrictions | 3 / 3 | 2 / 3 |
| Correctly abstained on comparable negatives | 2 / 2 | 2 / 2 |
| Whole document / passage-supported agreement | 6 / 6 · 6 / 6 | 5 / 6 · 5 / 6 |
| False positives / outright misses / qualifier misses | 0 / 0 / 0 | 0 / 0 / 1 |

The [six reserve documents](../validation/reserve-policy-panel.json) were sealed **at the same time** as the first panel, before either was scored. Only after the first panel was disclosed, its misses repaired and a second implementation explicitly locked did we score the reserve. Both predeclared grant controls still passed. The [immutable v2 reserve result](../validation/results-2026-12-01-reserve-policy-panel.json) has SHA-256 `75ce9946e4febe8018fba48a81b17951e2ff11373a4721258f0c44e5e3979432`. By contrast, the [v2 rerun of the disclosed primary](../validation/results-2026-12-01-primary-repair-v2.json) matched 13/13 on both fields: useful development checks, not 13 more unseen successes.

The reserve included publishing, teaching and reference services. Newsmax's restrictions were detected without confusing the publisher's own editorial AI with readers' obligations. Both fields passed on MasterClass and PR Newswire, as well as the Typing.com and StudySmarter negatives. On Power Thesaurus the AI detector emitted an unqualified prohibition: its terms bar using **outputs** to train AI products (lines 76–80), but separately require **prior written consent** to train on the **services or content** (line 84). The findings are consistent; the result omits the condition on the broader class of material. It remains a miss in both document and passage scoring. No reserve case was used to tune the scored version.

These six texts include positive rules, permission-qualified restrictions and genuine no-explicit-term controls; they do **not** include a pure full-document grant, wrong-actor-only policy, or wrong-document negative. The separate excerpt grants and the primary actor/inapplicability checks remain separate evidence. No current external expert annotation was identified for these six specific archive versions.

### What was frozen

Before predictions, a project AI reader separate from the detector author selected the operator, source bytes, field meanings, qualified passages, special cases, acceptance criteria and supplemental checks. It committed the primary and six-operator reserve on **2026-12-01 05:18:50 UTC**. The primary was scored only after an explicit code lock. There were **zero publisher requests**. See the [frozen primary manifest](../validation/fresh-policy-panel.json) and [immutable v1 result with rule, harness and source hashes](../validation/results-2026-12-01-fresh-policy-panel.json).

This is a different panel from the [earlier full-policy benchmark](full-policy-benchmark.md). Replaying that earlier panel after a [rule repair](policy-repair.md) is a development regression, not extra unseen evidence.

- Primary SHA-256: `da2c33c745a01fa699baa73f0e7a777c82949e5e13d594c43a39edd565c65347`; v1 result: `0559ec6233edc3d326e4a67bdac466ade640624a12efed2259d0b350c660c49d`.
- Separate six-operator reserve commitment: `6496c409f6bdc7dbebf3279807679c34764c7d6a02eba7e15d7fdf2ce7869a7d`. Its cases and labels were withheld from the author during development until the second code lock. The two panels must never be pooled as an independent validation of one version.
- Versioned [ScrapeBench archive and collection notes](https://huggingface.co/datasets/josephimperial/ScrapeBench/blob/3f605d1a50f273173eb6206ecbec9417d784c644/README.md): SHA-256 `5dc91095b9531bdfb352fb896622b48b9d28e4661f0a9ce0a3df306639c9a6ab`. No full publisher policies are redistributed. The manifests supply archive-member names, individual hashes, effective/revision dates where identifiable, terms URLs, and 1-based inclusive passage locators. A missing date is unknown. URLs are archive provenance, not verified present-day endpoints; the CBC and Britannica URLs in particular look atypical, but the checksummed bodies identify their issuer and scope.
- New means neither the same previously tested operator nor an alias, parent or shared policy: prior historical excerpts, full documents and live controls were checked, not just domain equality. Examples excluded include the corporate families of Condé Nast/Advance, RELX/Elsevier, People Inc./IAC, News Corp/Fox and National Geographic/Disney; syndication of an otherwise distinct publisher's near-identical terms was avoided. This is a practical ownership check, not an audit of all shareholders. Rolfje and Oh Sew Fearless were reserved for a separate live HTML check.

A post-freeze integrity audit also searched structured subject/domain and source-URL fields across 156 historical public validation JSONs (revision `229a780`) and 589 local validation JSONs: no selected operator domains or checked aliases appeared. Occurrence in a web-corpus population, as distinct from having been measured by this detector, is not an earlier test.

This evaluates *explicit reader-facing provisions in a particular archived text*, not legal conclusions or today's entire site. The production scanner fetched a controlled robots response, a synthetic homepage with one policy link, and the complete unmodified UTF-8 archived text as `text/plain`. It did not fetch real pages, infer document scope from a live URL, exercise access controls, or recover original HTML structure. A positive must reproduce the same rule on the document and its preregistered passage; a qualification must be reported on both where required. This is not a claim that the extractor returned the exact matching sentence. A negative is correct only on `no_evidence`, which does not grant permission.

### Disagreements and independent checks

- **Scraping:** the omitted restrictions were CBC (written permission), EBSCO (systematic collection with consent) and IBM (crawlers only as allowed by robots.txt). Al Jazeera's rule against assisting *unauthorized* mining and Newgrounds' traffic limit with a revocable search-engine exception triggered an unqualified rule instead. A blanket ban would misdescribe both.
- **AI:** Fragrantica, CBC, CommonLit, EBSCO and Britannica were all missed. The scopes differ: CommonLit addresses enabling third-party tools to train on educational materials; EBSCO distinguishes its website materials from its AI tools and outputs. CBC's general content clause and its separate commercial-authorization clause both matter.
- **No clause, different actor, wrong document:** Etymonline's terms and Stanford's general copying limits are not specific to either activity; a WTWH footer link labeled “AI Policy” is not the linked policy. HubSpot's customer contract lets **HubSpot** train with customers' data subject to opt-out, not vice versa. Beebom supplied its privacy/editorial statements instead of applicable visitor content-use terms: its classifier outputs remain visible but earn no credit. The external archive's own terms-only labels differ on Stanford and HubSpot: both external excerpts address general copying, not automation. The project's independent model reader agreed on both.
- **Independent reading:** a second project AI reader, given only the ZIP and [four prespecified member names](../validation/policy-second-reading.json), agreed on **8/8 binary presence judgments** (four documents × two fields); all three positive judgments overlapped a preregistered passage. The reader also recorded authorization, actor and other limits in its own words. Binary agreement is not evidence of exact label or span identity, not two independent human annotators, and not an accuracy estimate.
- **External labels:** ScrapeBench's terms-only scraping labels were model-generated; it describes auditing a 15% sample without publishing item-level audit flags. It supplies no AI-use label. [Noah Waisberg and **Maya** Lash's July 2023 legal review](https://zuva.ai/blog/llm-breach-of-terms-of-use/) corroborates the Los Angeles Times scraping provision in its 2022 terms; it is not a review of the archived 2025 version. The frozen manifest misstated Lash's first name; this bibliographic correction does not change any label or hash. [CBC's 2024 statement of claim](https://www.gilbertslaw.ca/wp-content/uploads/2025/02/Canadian-News-Media-Companies-v-OpenAI.pdf#page=81) corroborates the operator's reading of an earlier version, not a court finding or an independent review of the 2026 text. Fragrantica's revision log describes its anti-scraping and AI changes; this is the same operator, not an outside reviewer. No blind human adjudication of the new sample was available.
- **Affirmative grants:** both separately preregistered excerpts correctly yielded no restriction. [PLOS](https://plos.org/text-and-data-mining/) allows mining articles; it is a previously tested, human-corroborated clause, not a new full document or unlimited server access. [DeepSeek-R1’s pinned model license](https://github.com/deepseek-ai/DeepSeek-R1/blob/0cf78561f1d51c84a21b2190626b21116d5c68bb/README.md#7-license) allows training other models by distillation, subject to the relevant model licenses. It is *not* a grant over website content. Neither excerpt enters a full-document denominator. IBM and Newgrounds provide genuine conditional crawl/indexing allowances within restrictions; they are not standalone grants. No pure, independent full-policy grant was established for either field in this panel.

A post-score source check found IBM and Newgrounds in [ToS;DR's automated-access category](https://edit.tosdr.org/cases/150). The entries were pending bot suggestions, not approved human judgments; neither was added to the frozen reference. IBM's suggested excerpt concerns *transmitting programs*, whereas its actual crawl condition is in another clause.

### Reproduction

The blind v3 run used commit `92de35f`. Subsequent formatting changed the clauses file's SHA-256 to `c9cb4cc05644f13b82ec39877dbf62472183e969d70430d1c8df7e00f87770d7`, not its Python syntax tree. A separate offline rerun with that hash reproduced every final document decision and grant control exactly; it is not additional validation data.

Use the pinned ZIP, checkout `a2750ce` for v1 (rules introduced in `fe1f9dc`) and the [locked replay command](../scripts/replay_fresh_policy.py); it rejects changed label bytes or policy modules, and refuses to overwrite results. The original PLOS excerpt is optional: without it the replay marks that separately published control **not rerun**.

```sh
python scripts/replay_fresh_policy.py --archive /path/to/tos.zip \
  --panel validation/fresh-policy-panel.json \
  --lock-signals f538725ff9fdfcd3b43a9157af8367cc1554e1297834c5cb9dfa771dbed194a9 \
  --lock-clauses 2f1b03516191fc0e535633b9d945627993b3424f01d50a92d3e8f240af54b611 \
  --prior-plos-excerpt data/validation/publisher-policy-clause-inputs/plos-tdm.html \
  --output /path/to/new-result.json
```

The inherited result field `same_as_frozen_implementation` compares with the **historical** pre-repair detector; `same_as_explicit_code_lock` is the check for this version. Subsequent runs on the now-disclosed primary are development regressions, never fresh holdouts.

For the reserve, use the v2 rules from `e40baca`, the published `validation/reserve-policy-panel.json`, and replace the clauses lock with `38a47b7e6b8d35ec5b1cc84f641e5390b9335c9c07ce85964e83f73a51a5073f`; the signals lock is unchanged. A checkout including the data files is necessary if using relative paths. Both historical results remain independently reproducible; neither should be overwritten.

For the final test use the v3 rules from `92de35f`, the current replay script (including the final cohort commitment), `--panel validation/final-policy-panel.json` and `--lock-clauses da2788dd93324c4a3b98fa9acc9714392ce16ad8330c29c47363808480cefc6c`; the signals hash is still the one above. Final manifest SHA-256: `cbb8c7c72d376d23243ccbd264807130f4edaa7aac8bc8a12f82aa4afda73e93`; final result: `68c4d91faddc412212df8c779451c158e236d505451bfa08a2fe596e45b761b1`. Never pool the three unseen tests: each evaluates a different locked implementation.
