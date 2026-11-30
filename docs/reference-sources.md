# Bots and website lists

Reference data is refreshed separately from crawling. The scanner uses saved snapshots: no API calls per website, no hidden updates halfway through a study.

## Bot names and purposes

The checked-in [Radar snapshot](../src/web_openness/data/radar-bots.json) contains **1,612 records**, fetched on 28 November 2026. It preserves operator, multiple categories and user-agent patterns from the [Cloudflare bot API](https://developers.cloudflare.com/api/resources/radar/subresources/bots/methods/list/). Of these patterns, **632 distinct literal token candidates** can annotate matching names in robots.txt. Regexes, full browser strings and ambiguous names are not converted into robots tokens.

The separately sourced [21-token supplement](../src/web_openness/data/bots.json) retains familiar AI/search distinctions and Google's `Google-Extended` policy token. It is not an HTTP crawler identity. Existing single-category output remains compatible; `crawler.bot_categories.directory_matches` records Radar's category lists separately, with the snapshot date. A multi-purpose bot is not reduced to a binary AI/not-AI label.

**Limits:** this is a directory, not every bot on Earth. Exact name matching does not authenticate an operator. A directory pattern such as `Googlebot/` is deliberately not treated as a literal robots token; the curated supplement covers that product. Unknown names remain unknown. The snapshot does not refresh itself.

Refresh into a new file, inspect the diff, then replace the checked-in snapshot deliberately:

```bash
uv run python scripts/refresh_catalogs.py --keychain bots --output data/catalogs/bots-proposal.json
```

Create `data/catalogs/` first if needed. `--keychain` reads the project's macOS Keychain item; other systems use `CLOUDFLARE_API_TOKEN` supplied by a secret manager. Never put tokens in command arguments, tracked files or logs. The old `scripts/update_bot_catalog.py` refreshes the small documentation-based supplement, not the Radar directory.

The refresh follows pagination, rejects duplicate identities and incomplete/error responses, caps bytes and pages, spaces requests by at least two seconds, and never retries or follows redirects. One live response exposed a null operator; the importer now preserves that unknown rather than inventing an owner. The successful refresh used four requests; the initial schema check used one.

## Website selection and categories

For the current 176,647-host catalog, source-labeled facets, corpus estimates and offline ranking commands, use the [site catalog guide](site-catalog.md). The ten-domain run below documents the original Radar integration.

Use a **fixed [Tranco list ID](https://tranco-list.eu/)**, not an unrecorded “latest” list. Tranco combines rankings; it is not a census of websites or a measure of visits. Some highly ranked domains are infrastructure, not readable websites.

```bash
uv run python scripts/refresh_catalogs.py --keychain frame \
  --list-id PY4VJ --limit 10 --categories 3 \
  --output data/catalogs/my-reviewed-frame
```

This makes two Tranco requests and three Cloudflare requests, **zero requests to the selected websites**. The Tranco download is the pinned full list; `--limit` controls retained rows, not a representative sample. Category lookups cover the first N retained rows, default zero, capped at 100.

| Output | Use |
| --- | --- |
| `manifest.json` | List ID, source configuration, retrieval time, input hashes, exact ranks, raw Cloudflare categories and their time range. |
| `categories.csv` | Human-readable source labels; separate Tranco rank, Cloudflare rank and Cloudflare bucket. Unrequested lookups are explicit. |
| `frame.csv` | Input for the existing `frame-sample` command after human review. |

All new rows start **ineligible / sector not reviewed**. Assign an existing research sector, set `eligible=true` and clear the exclusion reason before sampling. Do not translate a broad label such as “Technology” into a research sector automatically. Geography stays unassigned. The convenience popularity bands are rank ≤1,000, ≤100,000 and the remainder—not scientific cutoffs.

The [recorded smoke test](../validation/reference-pipeline-2026-11-28.json) used list **PY4VJ**, retained ten domains and successfully annotated `google.com`, `cloudflare.com` and `amazonaws.com`. Their source labels were Search Engines, Technology and Technology. The [category API](https://developers.cloudflare.com/api/resources/radar/subresources/ranking/subresources/domain/) may return a rank, a bucket, both, or neither; a bucket is never converted into an exact rank. Local tests cover missing ranks, empty categories, malformed lists, pagination and failures. This small test validates the connection, not global classification accuracy.

## Data attribution

Radar API data is provided by Cloudflare under [CC BY-NC 4.0](https://developers.cloudflare.com/radar/); that license applies to this data, **not the project code**. The saved snapshot normalizes field names, selects fields and sorts records. Tranco has [source-specific attribution and licensing](https://tranco-list.eu/); retain those with published datasets. The older documentation-based supplement records its own CC BY 4.0 sources. Research results should cite the list ID and snapshot date.
