# Did the BBC fix generalize? November 30, 2026

**Both policy fields remain Testing.** The collector now recognizes the historical BBC permission requirement, but a miss on an unfamiliar passage remains common. A missing match does not mean the site permits scraping or training.

| English passages tested | Scraping | AI use, including training | What counts |
| --- | ---: | ---: | --- |
| [Original development set after the BBC repair](../validation/results-2026-11-30-policy-development.json) | 5/5 | 5/5 | Includes controls that correctly produced no restriction, not just detected restrictions. |
| [First held-out panel](../validation/results-2026-11-30-policy-holdout.json) | **0/4** | **0/3** | Independent labels for comparable restrictions; six additional field comparisons unscored. |
| [Same first panel after second repair](../validation/results-2026-11-30-policy-wave2-first-panel-development.json) | 4/4 | 2/3 | Development replay, **not** new validation. The original development set [remained 5/5 and 5/5](../validation/results-2026-11-30-policy-wave2-original-development.json). |
| [Second held-out panel](../validation/results-2026-11-30-policy-second-holdout.json) | **1/4** | **1/3** | Nine new operators, seven comparable restrictions. Two further scraping excerpts lacked their governing prohibition. |

Each result compares one field with a label for a specific passage. For a qualified restriction, the scanner must also flag qualifying language; the flag does not explain the exception. Scores are not site-wide legal judgments, a representative accuracy estimate, or counts of independent reviewers. Neither panel measures precision against a representative set of permissive policies.

### First panel: structures missed, then used for development

The first [design](../validation/policy-holdout-design.json) froze the [BBC repair](https://github.com/shayne-longpre/web-openness-index/commit/949172f7b6fd08f50d0a44babfac9622d4a46e39) before replay. An explicit permission heading could govern the next paragraph or flat list. This recovered BBC without carrying that heading into a quotation, a new section or a reviewer-only heading.

- The scanner missed **both** fields for Condé Nast, The Economist and Scribd. [Waisberg and Lash's dated review](https://zuva.ai/blog/llm-breach-of-terms-of-use/) identifies the restrictions and supplies the historical passages. Written-consent conditions, a search-index exception and a prohibition introducing numbered clauses do not all have the same scope.
- The [approved Craigslist point](https://edit.tosdr.org/points/8466) was the fourth scraping miss. Its prohibition also occurred in the full terms captured November 30. That transfer was missed too; it is the **same clause and operator**, not a fifth independent comparison.
- Frontiers' qualified mining permission and IPFS's mixed reuse and attribution terms are not blanket grants for automated collection or training. Four field comparisons were unscored. Two approved ToS;DR excerpts (McDonald's and W3Schools) lacked the governing prohibition; neither a service label nor a missing scanner match supplied it. The [label manifest](../validation/policy-holdout-labels.json) records those six non-comparisons.

The second repair recognizes an explicit list introduction, numbered paragraphs with a shared parent and numbering prefix, collecting material with named tools, and a prohibition that starts with the protected work. It stops at section boundaries or ambiguous carveouts. The Economist, Scribd and Craigslist (including full-page transfer) now match. Condé's scraping condition matches; the AI activity occurring after the indexing exception still does not. These are repairs on known cases.

### Second panel: full outcomes with the revised rules frozen

The [second design](../validation/policy-second-holdout-design.json) fixed the detector and source selection before replay. The [label manifest](../validation/policy-second-holdout-labels.json) distinguishes dates of annotations from dates of original works and agreements, records source locators, and pins the exact test inputs.

| Primary material and external reference | What the comparison showed |
| --- | --- |
| [Turnitin](https://edit.tosdr.org/points/10036), [Huawei](https://edit.tosdr.org/points/8033), [Nextcloud](https://edit.tosdr.org/points/16972), [Kickstarter](https://edit.tosdr.org/points/10789) | All four approved ToS;DR points contained a recognizable prohibition for readers. Turnitin matched. Huawei's device/program list, Nextcloud's forum automation restriction with a search-engine exception, and Kickstarter's negative imperative did not. |
| [SparkNotes](https://edit.tosdr.org/points/8683), [Malwarebytes](https://edit.tosdr.org/points/17578) | Approved classifications, but the supplied list fragments omit their governing words. Both unscored; not correct negatives. |
| [Penguin UK book sample](https://cdn.penguin.co.uk/dam-assets/books/9781529158892/9781529158892-sample.pdf) and [Matilda Battersby's independent reporting](https://www.thebookseller.com/news/penguin-random-house-underscores-copyright-protection-in-ai-rebuff) | Matched the prohibition on using **this work** for AI training in the copyright notice of a 2025 edition. The October 2024 report describes the notice, not rights for all Penguin titles or websites. |
| [Elsevier Swiss agreement, §1.4](https://consortium.ch/wp_live/wp-content/uploads/2024/06/Elsevier_Journals_agreement_2024-2028.pdf), [Wiley Swiss agreement, amended §4.2](https://consortium.ch/wp_live/wp-content/uploads/2025/07/Wiley_Journals_agreement_2025-2027_redacted.pdf), and the [Fribourg university library guide](https://www.unifr.ch/biblio/en/search/ai-restrictions.html) | Both **qualified** restrictions were missed. Elsevier addresses subscribers' use of licensed material in open AI tools. Wiley permits specified academic research while restricting commercial use of models trained on a material quantity of licensed content. Neither is a blanket training ban; license, actor and use matter. One independent guide covers both contracts. Wiley's June 2025 amendment superseded the original wording. |

### Traffic and reproduction

The [traffic receipt](../validation/policy-holdout-traffic.json) records **four scanner requests**: Craigslist robots and terms returned 200; McDonald's and W3Schools robots returned 403, so neither terms page was requested. No retries, browser or additional publisher probes in wave two. Research lookups to annotation services, publisher documents and library references are separate from scanner traffic.

The [replay](../scripts/replay_publisher_policy.py) feeds HTML-encoded original wording or a saved HTML body through the normal robots, page and policy probes with a two-response mock transport. It tests recognition **given the passage**, not document discovery, current terms, native PDF support or enforcement. The public manifests contain hashes and locators rather than republished source text. With the private hash-matched inputs present, run:

```sh
uv run python scripts/replay_publisher_policy.py --labels validation/policy-second-holdout-labels.json --inputs data/validation/policy-second-holdout --output /tmp/policy-second-holdout-replay.json
uv run pytest -q tests/test_publisher_policy_scanner.py tests/test_policy_signals_probe.py
```

Before promoting either field, compare the next frozen version with independently marked spans in unseen full documents, including positive permissions and contrary examples. Record the actor, material, activity and exact exception; do not convert missing context to permission.
