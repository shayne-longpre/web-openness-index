# Can the scanner tell who a publisher's restrictions apply to?

**Keep both policy fields in Testing.** The scanner can point to English wording worth reviewing. It does not determine whether a particular reader can collect an article, why an exception applies, or whether training, search and retrieval have the same terms.

The [November 30 follow-up](readiness-policy-holdout.md) restored the BBC case and tested two disjoint panels. On the second panel the revised scanner detected one of four comparable scraping restrictions and one of three AI restrictions. The November 29 development results below are retained as a baseline, not the current score.

## November 29 development panel

| Signal | Before → after, same labels | What the comparisons establish |
| --- | --- | --- |
| `legal.scraping_restrictions` | 3/5 → 5/5 | The dated Guardian and NYT restrictions were found and flagged as qualified. So was The Nation's much longer enumeration. PLOS's affirmative mining permission did not trigger a prohibition. The detector does **not** output “permitted”; silence would look the same. |
| `legal.ai_restrictions` | 3/5 → 4/5 | A direct FT restriction on use of content for AI/ML was recovered. The BBC permission requirement is still missed: the heading supplies the condition and the following text names the activity. The two negative controls are not two permissive publishers. |

These are ten expectations across eight texts, **not** ten independently labeled sites, prevalence estimates, or held-out accuracy. Five expectations come from [Waisberg and Lash's July 2023 human review](https://zuva.ai/blog/llm-breach-of-terms-of-use/): Guardian and NYT scraping, PLOS mining permission, and FT and BBC AI restrictions. ToS;DR's [approved NYT annotation](https://edit.tosdr.org/points/7646) corroborates scraping only; it adds no test case. The other five expectations are this project's readings of operator documents. Some cases informed the fixes.

## What was actually compared

| Policy input | Human source and boundary |
| --- | --- |
| Guardian, March 2023; NYT, December 2022 | Historical policy text quoted in the external review. Written approval qualifies the restrictions. NYT's separate search-index exception concerns caching/archiving, not a general search license. The reviewers' inference about training from older wording is **not** scored as an explicit AI clause. |
| [PLOS article-mining declaration](https://plos.org/text-and-data-mining/) | PLOS permits mining of published articles; the outside review records that. This does not authorize unlimited server access. The separate [privacy statement](https://plos.org/privacy-policy/) constrains PLOS's use of submitted personal information, not readers' use of articles. Only the former has an external reference label here. |
| Financial Times and BBC | Historical text and labels from the external review, **not** live publisher scans. An express restriction that includes training and a permission heading applying to development/training pose different extraction problems. |
| [The Nation](https://www.thenation.com/terms-use/) | The 2016 site terms cover manual as well as automatic scraping, subject to express exceptions. A permission for temporary personal copies is limited to printing/offline viewing. These passages do not name AI training. |
| [Guardian, November 2026](https://www.theguardian.com/help/terms-of-service) | Entire previously saved policy body, including its amendment history; both hints and qualifying language found. A current operator document corroborates the meaning but is not an independent second annotation. |

The remaining publisher-pilot cases were **not** scored using these labels. A working Ghost membership tier, a meter or a 402 payment challenge says nothing on its own about training rights. [The source register](../validation/publisher-clause-sources.json) records the gap. Adweek's [NYT reporting](https://www.adweek.com/media/the-new-york-times-updates-terms-of-service-to-prevent-ai-scraping-its-content/) is evidence about a later training clause, not a reference label for the earlier NYT excerpt.

## Reproduce and interpret

The [manifest](../validation/publisher-policy-replay.json) gives the source version, paragraph locator, hash, actor/activity notes and expected meaning. Seven private fixtures are original policy wording in minimal paragraph markup, not complete HTTP captures. The eighth is a hash-checked saved Guardian page. External source text is not redistributed. [The replay](../scripts/replay_publisher_policy.py) passes each body through the normal robots, homepage and policy probes using two mock responses, with no network fallback. Its synthetic allow-all robots response isolates the text question; it does not describe any publisher's crawling rules. With those local inputs, run:

```sh
uv run python scripts/replay_publisher_policy.py --output /tmp/publisher-policy-result.json
uv run pytest -q tests/test_publisher_policy_scanner.py tests/test_policy_signals_probe.py
```

The [before](../validation/results-2026-11-29-publisher-policy-before.json) and [after](../validation/results-2026-11-29-publisher-policy.json) receipts retain every outcome, including the miss. The [portable regression tests](../tests/test_publisher_policy_scanner.py) exercise 15 deliberately constructed controls twice, as direct pages and as linked terms. They check source attribution, qualifying language, permissions, reported or quoted rules, confidential reviewer material, unrelated references to AI, and the difference between a restriction on training and on general AI use. They are not additional external labels.

For a stronger policy benchmark, hold out unseen publisher versions and have two people independently mark the operative spans, actor, content, activity and exceptions. Include permissive policies, policies silent on AI, multi-paragraph exceptions, competing documents, and training vs. retrieval/search. A machine-readable qualifier flag is not a substitute for those distinctions.
