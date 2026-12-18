# Which websites should we study?

For a reproducible draw or a weighted comparison, see [Choose sites, pages and weights](study.md).

Use the **site catalog** to choose a sample. Use the **scanner** to measure access on a particular URL, on a particular date. Popularity, corpus presence and website purpose are different things; none establishes that a site is open.

**Is the subscription paid?** Look up the publisher’s own documentation first: `uv run python scripts/publisher_offers.py https://stratechery.com/`. The [reviewed offers](../validation/publisher-offers.json) list the named product or content, free/paid options, first-party source and review date. A separate `work` value is populated only for an exact URL independently tied to a tier in a publisher catalog. Missing entries mean unknown. These are reference annotations, not an automated classifier. Pass `--publisher-offers` to the offline `join` command to include them alongside, never instead of, a snapshot’s original signals; the review and observation dates may differ.

| Question | What we have | What it does not tell us |
| --- | --- | --- |
| Which sites are popular? | 100,000 usable entries from [Tranco PY4VJ](https://tranco-list.eu/list/PY4VJ). Lower rank comes first. Two wildcard placeholders are excluded without renumbering the rest. | Visits, a complete website census, or whether a ranked host serves readable pages. |
| Where did older training data come from? | [Data Provenance Initiative](https://github.com/Data-Provenance-Initiative/Data-Provenance-Collection/tree/ce6662deccf011574427b6f112df479d261960b8): published host token counts for C4, RefinedWeb and Dolma, plus URL counts for the C4 top 2,000. All 1,999 overlapping C4 token counts agree. | Counts for unlisted hosts. This is the published subset, not three complete corpus inventories. |
| What about a newer model? | From AI2’s [Dolma 3 6T release for Olmo 3 32B](https://huggingface.co/datasets/allenai/dolma3_mix-6T), four random whole shards out of 36,936 Common Crawl shards: **501,751 documents; 66,072 named hosts**. Count documents and UTF-8 text bytes; estimate document totals **with sampling error**. | Exact tokens, the rest of the mix, model memorization, commercial model exposure, or a reliable order among close-ranked hosts. |
| What do sites do? | Keep historical content labels, dated operator-description reviews and Radar directory entries side by side. **296 of 176,647 hosts** have at least one label; 287 have a topic. | Absence of a label is not “Other.” A CDN or a hosting platform does not describe its tenants. |

## Use it

From a checkout with dependencies installed:

```bash
uv run python scripts/site_catalog.py --db data/catalogs/sites.sqlite init
uv run python scripts/site_catalog.py --db data/catalogs/sites.sqlite rank --by tranco --limit 100000
uv run python scripts/site_catalog.py --db data/catalogs/sites.sqlite rank --by c4_tokens --label topic news --limit 100
uv run python scripts/site_catalog.py --db data/catalogs/sites.sqlite cohort --label topic news --limit 100
uv run python scripts/site_catalog.py --db data/catalogs/sites.sqlite rank --by dolma3_docs --parent --limit 1000
uv run python scripts/site_catalog.py --db data/catalogs/sites.sqlite explain patents.google.com
uv run python scripts/site_catalog.py --db data/catalogs/sites.sqlite estimate www.theguardian.com
```

`init` makes four requests to reference publishers, none to ranked websites; no account or token. It refuses to replace a database. All other commands are offline. Top 100, 1k, 10k and 100k by Tranco each took under 0.4 seconds on the pilot laptop, excluding output to the terminal. Other rankings return fewer rows when fewer hosts have measurements. Ranking is not permission to crawl.

To analyze access, run `join SNAPSHOT.json --signal human.login_required` after the same script and database arguments. The result keeps the requested URL, run ID, observation time and outcome alongside **exact requested-host** evidence. A redirected page is still an observation about that request, not a policy of its whole domain. Missing measurements stay missing.

## Taxonomy and joins

| Facet | Examples and unit |
| --- | --- |
| Topic: what is published? | News, law, health, education, books, technology, business. Keep all three historical topic slots and free-text detail; mixed sites can have several. |
| Service: what does a visitor do there? | Read a periodical, search a reference database, buy goods, use social media, read research or retrieve a preprint. Preserve historical “Other” and its detail separately. |
| Operator: who runs it? | Government, nonprofit, etc., only when supported by the [reviewed source](../validation/site-labels.json). A site about government is not necessarily run by government. |
| User content | Historical source’s moderation label, including explicit “None”; a blank cell is unknown. No claim about current moderation. |
| Directory category | Radar’s own category and ID, not our sector judgment. The [three saved responses](../validation/reference-pipeline-2026-11-28.json) are not a classification of the top 100k. |

Every label retains its raw wording, source and row/column or URL. Six exact hosts have new operator-sourced reviews, not six independent annotators. We do not import annotator names or sensitive-content judgments. `explain` lists both sources when they overlap. The same count from two sources counts once; if they disagree, the host is excluded from that metric’s rank until resolved. Ties sort by host. Corpus and popularity tables form a union, not an intersection.

Use exact hosts by default: `patents.google.com` is not `google.com`. Optional `--parent` sums corpus counts across listed hosts but takes the **best** observed popularity rank. Filtering first includes only hosts that actually carry the label. The bundled public suffix list keeps hosting tenants separate; a suffix apex can have an exact rank without a registrable parent. Non-host corpus labels such as `s2` are audited exclusions, not sites.

For “popular news sites,” `cohort` keeps the label on the exact host and shows **which host the rank belongs to**. For example, `news.yahoo.com` can use the published rank for `yahoo.com`; its siblings can share that rank. This does not estimate traffic on Yahoo News or label all Yahoo services as news.

## How much confidence in Dolma 3?

We ranked the frozen web shard paths by SHA-256 of a fixed seed and path and read the first four **in full**. This is a reproducible equal-probability cluster sample; documents are not independent draws. We did not pool an earlier exploratory art-only sample with it. We checked each compressed file’s digest and reconciled every document and byte. Sixteen rows lack a usable named host, have conflicting origins, or contain an IP literal; they remain in the denominator. We never visited the URLs in the corpus.

For an observed host, multiply its sampled document count by 36,936 / 4. The standard error uses the variance of the four **shard totals including zeros**, with finite-population correction. For example, the Guardian contributed 1,034 sampled documents: estimated 9.55 million **±6.84 million standard error**. That uncertainty is too large for a model-exposure leaderboard. Sites unseen in four shards get no estimate. The next useful run would draw more shards across topic and quality strata, record inclusion probabilities, and compare rank stability on a held-out draw.

The [release receipt](../validation/dolma3-web/manifest.json) records the selected files and hashes. The [compressed host totals](../validation/dolma3-web/hosts.csv.gz) contain only host, four shard counts and text bytes; no text, URLs, credentials or literal IPs. Derived from AI2’s ODC-By-licensed release; credit AI2 and its upstream sources. To reproduce from raw files, download the receipt’s tree URL and four shard URLs, name each local shard `<directory>--<filename>`, and run `scripts/dolma3_sample.py TREE_JSON SHARD_DIR NEW_OUTPUT_DIR` with Python and `zstd`. The receipt hashes the uncompressed CSV. Retain [Tranco's source terms](https://tranco-list.eu/), [DPI attribution](https://github.com/Data-Provenance-Initiative/Data-Provenance-Collection), and [Radar attribution](reference-sources.md) in downstream work.
