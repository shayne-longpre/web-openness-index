# Which web are we measuring?

**First wave: draw 1,000 ranked domains.** Keep one homepage per domain. Where appropriate, freeze one reviewed work for comparison. A homepage, an article and a site's terms can disagree. Never replace a refusal with an easier page.

[What we can measure](readiness-technical.md) · [250-site pilot](static-pilot.md) · [Source catalog](site-catalog.md)

## 1. Freeze the sample before visiting sites

Use the [catalog setup](site-catalog.md#use-it) with the database name below. Only `init` retrieves source lists. Skip it if the database exists.

```sh
uv run python scripts/site_catalog.py --db data/catalogs/research-index.sqlite init
uv run python scripts/study.py plan data/catalogs/wave-1.json --size 1000 --seed wave-v1
```

**A plan is not a crawl.** Inspect hosts before dispatch. Keep opt-outs, non-web services, redirects, policy exclusions, failures and missing visits in the ledger. Record the reviewed host and page; never guess that the apex, www and every subdomain have identical rules.

The default ranks domains by [Tranco](https://tranco-list.eu/list/PY4VJ). Split the ordered **usable entries** into three bands. Shuffle each by seeded hash and draw one per band in turn until the target is met, skipping exhausted bands. Precommit the seed. Reuse the same catalog, metric and seed for larger samples; recompute selection probabilities at each size.

| Size tested offline | First 1,000 | Next 9,000 | Remaining 90,000 |
| ---: | ---: | ---: | ---: |
| 1,000 | 334 | 333 | 333 |
| 10,000 | 1,000 | 4,500 | 4,500 |
| 100,000 | 1,000 | 9,000 | 90,000 |

The smaller lists were exact prefixes of the larger ones. The upper bound is this list, not the whole web. For **only the top contributors**, add `--design top --metric c4_tokens`. This describes that slice alone. Other choices: `rf_tokens`, `dolma_tokens`, `c4_urls`, `dolma3_docs`, `dolma3_bytes`, `visits`. Only positive measured contributors enter a ranked frame.

Use one registrable domain, respecting private suffixes. Keep a ranked suffix apex separate from its tenants. For corpus counts, sum observed hosts and target the highest contributor. For ranks, take the best-ranked host. Identical copies count once; conflicting counts exclude the domain for that metric. A score belongs to the **domain**, not the page.

## 2. Choose pages by the question

| Question | Page frame | Pilot check |
| --- | --- | --- |
| What does an ordinary visit encounter? | One permitted root. A service can be homepage-only. | 127 complete HTML homepages out of 250 selected. |
| What can someone read from the homepage? | Shortlist same-origin permalinks, then article headings, then story paths. Draw in the first nonempty tier. | 228 of 2,472 eligible links on 80 sites, up from 50 with the original procedure. |
| What did a public training corpus contain? | Draw distinct eligible HTTPS paths on the exact host from four frozen Dolma 3 web shards. | 352 shortlisted from 2,031 paths on 140 hosts. |
| What do people actually visit? | Draw from dated pageview counts supplied by a data owner. | No visits or pageviews bundled. |

Only 54 hosts had both kinds of candidate. Keep the two panels separate: an archive may contain stale URLs and the homepage favors promoted stories. Neither represents every page. **Candidates were not revisited.**

Add `--study-dir data/catalogs/shortlists --study-seed page-v1 --study-pages 3` to an approved scan. It saves private per-snapshot records without extra requests. The selector filters external links, risky path patterns and nofollow links. Check the URL and page type manually before freezing one, record exclusions, and recheck current rules and opt-outs before any request. A manual choice is descriptive, not a random page.

For archived pages, install the [pinned shards](site-catalog.md#how-much-confidence-in-dolma-3) and run offline:

```sh
uv run python scripts/corpus_pages.py validation/static-pilot-results.jsonl data/catalogs/pages.json --seed pilot-1 -k 3
```

Replace the pilot input with the plan for a new wave. `--top` orders by observed UTF-8 text bytes, or by views with `--views FILE`. Supply pageviews as `{"source":"…","period":"2026-11","pages":[{"url":"https://example.org/story","views":42}]}`. A uniform draw records the conditional probability min(1, k / eligible). Repeated archive rows for a URL contribute bytes, not extra slots. Do not publish raw paths.

## 3. Compare weights without changing the question

```sh
uv run python scripts/study.py report validation/static-pilot-results.jsonl --common
uv run python scripts/study.py report validation/static-pilot-results.jsonl --by function --purpose ai_search --weights equal tranco
```

**Did the homepage rules exclude GPTBot or ClaudeBot?** Of 250 purposively selected sites, 207 gave interpretable rules and 91 excluded at least one (44%). Restricting to positive observations of *every weighting metric* leaves 179 sites; 148 have interpretable rules and 83 exclude at least one. On those same 148:

| Weight | Share excluding either name | Weight with readable rules, out of 179 |
| --- | ---: | ---: |
| Equal | 56.1% | 82.7% |
| Popularity proxy (1 / √Tranco rank) | 47.4% | 90.3% |
| C4 tokens | 56.1% | 83.3% |
| RefinedWeb tokens | 60.0% | 86.4% |
| Dolma tokens | 59.0% | 80.9% |
| Dolma 3 sampled text bytes | 56.8% | 68.8% |

The change from 44% to 56% comes from **which sites have data**, before any reweighting. Neither is a web-wide estimate. Ranks are not visits, corpus totals are not model use, bytes are not tokens and a robots rule isn't enforcement. Don't pool corpora. [Machine-readable comparison](../validation/study-pilot.json).

For one future wave, replace the pilot file with a directory of root snapshots and pass `--plan PLAN` and optionally `--profiles DIR`. Missing planned hosts remain unknown. To use measured visits, pass `--visits FILE` before the subcommand and use `--weights equal visits` or `--metric visits`. Format: `{"source":"…","period":"2026-11","domains":{"example.org":123}}`. Supply aggregate counts only.

- For the stratified draw, each site's weight is exposure divided by its probability of selection. The report divides the sum for exclusions by the sum for known outcomes. Without a plan the comparison is descriptive.
- `--common` keeps the same positive-weight sites for all rows. Otherwise each metric has its own coverage. Missing exposure is not zero. The two extreme bounds assign every unknown outcome to no or yes **within known exposure**. They are not confidence intervals.
- For pages, run `uv run python scripts/study.py page-report SNAPSHOTS PAGES.json --plan PLAN.json`. Match only the measured URL. The weight uses the domain probability times the conditional page probability. Omit `--plan` for a fixed host list or a descriptive top slice; no inference to other hosts. Keep the number of sites without eligible pages visible.

## 4. Slice by function, subject and format

Following [Consent in Crisis, Appendix](https://arxiv.org/pdf/2407.14933#page=27), separate what a site **does** from what it covers and who contributes. Groups can overlap; don't add the rows. Keep unknown separate from “other.”

| `--by` | Meaning and source |
| --- | --- |
| `reviewed_function`, `reviewed_topic` | [First-wave review](domain-review.md): one broad role and subject per supported host. Use an annotated plan or `--labels`. |
| `candidate_kind`, `label_status` | Separate likely sites, infrastructure and shared services; check how much evidence is available. |
| `function` | Exact-host service: periodical, reference, academic, social, government, commerce, company, research repository, scholarly publishing or other. Explicit service details add forum, blog, news and review tags. |
| `topic`, `user_content` | Historical [DPI annotations](site-catalog.md): e.g. news, health, technology, legal. User contributions: none, strong or weak moderation. Not a current audit. |
| `domain_topic` | Optional historical directory context at the **domain** level; never propagated as a host's function. |
| `format`, `language` | The actual HTML: at least 200 paragraph characters, descriptive image, audio, video or preformatted block; declared HTML language. Static hints, not rendered or playable content. |
| `schema_hint` | Structured descriptions such as forum, product, article, blog, documentation or dataset. A nested reference may describe a different page. |

Only 38 exact ranked hosts in 100,000 have catalog function labels. For broader historical topics, download the [Curlie v1 benchmark](https://zenodo.org/records/19943663) and pass `--curlie data/catalogs/curlie-v1.tar.gz` before `plan` or `report`. We checked its digest and matched 15,077 ranked domains and 123 pilot domains. It favors older curated sites. Credit Weiß & Baumann, [Curlie](https://curlie.org/) and [Homepage2vec](https://doi.org/10.6084/m9.figshare.19406693.v5). The archive and domain-level labels stay local.
