# What changes when we test the entire policy?

**Both fields remain Testing.** On nine comparable held-out documents, the frozen detector matched **5/9 for scraping and 5/9 for AI use** when a positive rule also had to recur on the marked passage. Scraping looked better at **6/9** if only the whole document had to produce a rule. Neither figure is the fraction of restrictions the collector found.

| Separate splits | Scraping | AI use |
| --- | --- | --- |
| Development transfer: two previously seen operators | 1/2; Craigslist matched, Condé Nast missed | 1/2; correctly abstained on Craigslist, missed Condé Nast |
| Ten held-out operators: nine comparable | **4/8 restrictions** supported by the marked passage; 1/1 correct abstention | **2/6 restrictions** supported; 3/3 correct abstentions |
| One inapplicable document in that holdout | Raw Story's entire page governs commenters; unscored | Same page unscored, not another correct negative |

**Scraping:** Bloomberg, NPR, Fox and Hearst matched with supporting passages. The National Geographic Society, People Inc. and The Atlantic were missed. AP produced a qualifying rule in the full text, but that rule did not reproduce on its preselected automated-access clause. It may refer to other wording or need adjacent context; we did not award a span match. The Conversation's document had no explicit restriction on reader collection.

**AI:** Fox and People Inc. matched; National Geographic Society, AP, NPR and Hearst were missed. The Conversation asks **authors** not to use AI to create submissions; that is not a restriction on readers reusing published material. Bloomberg and The Atlantic have reuse restrictions but no explicit AI-use restriction in these inputs. Silence here does not establish permission.

## Where the labels came from

The [frozen manifest](../validation/full-policy-panel.json) records the actor, activity, exceptions, dates where known, original policy URL, exact source lines, input hashes, rule-version hashes and disjoint split. Its digest was recorded before predictions. The [complete receipt](../validation/results-2026-11-30-full-policy-panel.json) retains every result; none of these cases was used to tune a new detector.

- **Archived documents:** [ScrapeBench, pinned release](https://huggingface.co/datasets/josephimperial/ScrapeBench/blob/3f605d1a50f273173eb6206ecbec9417d784c644/README.md), by Joseph Marvin Imperial, Daniel Slate and Noam Kolt. We replayed each entire supplied text verbatim; these are not the original HTML response, a complete archive of every policy affecting a site, or proof of its current policy. Exact original collection days are unavailable. The twelve records contain twelve distinct operator agreements, not twelve necessarily independent legal drafting styles.
- **External scraping labels:** ScrapeBench distinguishes terms from robots. We used its terms-only field and preserved its original label even on Raw Story's mismatched page. The authors report GPT-5.2 classification and human auditing of a 15% sample, **not** human adjudication of these twelve specific documents. Its “permissible” class means no explicit prohibition found, not an affirmative grant.
- **Independent human cross-checks:** approved ToS;DR points for [Bloomberg](https://edit.tosdr.org/points/19637), [National Geographic](https://edit.tosdr.org/points/9940) and development-site [Craigslist](https://edit.tosdr.org/points/8466) cover recognizable scraping clauses, not every exception or AI use. [Waisberg and Lash](https://zuva.ai/blog/llm-breach-of-terms-of-use/) reviewed earlier versions of The Atlantic, Hearst and Condé Nast. The full archived wording controls; these historical readings are **not** a second current review.
- **AI and qualifications:** ScrapeBench supplies **no AI-use labels**. Before the run, the project AI assistant coded the publisher-authored text itself, including who it addresses, line spans, exceptions and when to abstain. The [Society's published terms](https://www.nationalgeographic.org/terms-of-service) corroborate the wording but are not an independent human annotation. Do not describe this as a two-human benchmark or a representative accuracy estimate.

There is **no document-wide affirmative grant in the frozen holdout**. A conditional allowance for search indexing in the People Inc. terms is not permission to train models or scrape without limits. Separately, [PLOS explicitly permits mining its published articles](https://plos.org/text-and-data-mining/); that [previous, human-corroborated clause control](../validation/publisher-policy-replay.json) [produced no restriction on the same plain-text path](../validation/results-2026-11-30-full-policy-grant-control.json). That tests whether a grant is misread as a ban; the collector does **not** output permission. It is not a thirteenth full document. Raw Story's commenter-only page, The Conversation's author instructions and a genuinely silent policy also have distinct reference labels.

## Reproduce or independently review

Download only the pinned [terms ZIP](https://huggingface.co/datasets/josephimperial/ScrapeBench/resolve/3f605d1a50f273173eb6206ecbec9417d784c644/data/tos.zip) to a private path. The [offline runner](../scripts/replay_full_policy.py) verifies archive and member digests and replays the unmodified UTF-8 bytes through the normal linked-policy probe's **text/plain** path. A mock homepage link and robots response isolate classification from discovery and access; no tested publisher was contacted. Plain text lacks the original HTML headings and list structure. An expected positive must yield the required qualification where specified; for the stricter column the same qualified rule must also recur when the labeled lines are tested alone. This is a diagnostic, not proof the production rule matched a particular span. The report distributes no original terms.

```sh
uv run python scripts/replay_full_policy.py --archive /path/to/tos.zip --output /tmp/policy-panel.json
uv run pytest -q tests/test_full_policy_panel.py
uv run python scripts/replay_full_policy.py --blank-review-form --output /tmp/policy-reviewer-a.json
```

For expert annotation, give two reviewers **only** separate blank forms and the pinned archive, not the labels or predictions. Each records scope, meaning (including explicit grant, mixed or ambiguous), actor, material, activity, all governing spans and exceptions. Compare independent forms before adjudication and publish disagreement counts; do not relabel these reviewed documents as a fresh holdout. No human reviewers have yet been contacted or completed those forms.
