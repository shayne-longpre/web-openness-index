# Implementation and live checks — 28 November 2026

This is the first tranche's historical record. See [Ready scopes and stronger collection tests](readiness-core.md) for the subsequent tranche and current totals.

**113 fields have code. 34 now have matching, independently labeled live observations. None is certified Ready across its full stated range.** These counts measure different things; 113 is not a count of independent openness measures.

## What changed

| Priority | Delivered | Remaining limit |
| --- | --- | --- |
| Browser and accounting | PR #5 merged; follow-up preserves unexpected errors, drains pending routes, and closes resources after setup/cleanup failures. Every attempted probe accounts for its registered fields. Batch exports include jobs without snapshots. | Early failures can still lack snapshots; their signal values and request counts remain unknown, not zero. |
| Bot categories | A 21-token, dated catalog with source/license records; an updater reproduces the upstream table. Unknown declared tokens and their page-path policies are retained. | The reference is a selection, not an exhaustive bot census. No token is impersonated and no directory is queried during scans. |
| Core measurements | Saved response inputs, independent labels, offline comparison, and a metadata recheck command. Fixed Open Graph tags using `name` rather than `property`; stopped fetching topic indexes as pricing documents. | These examples do not cover every parser edge case or every website. Policy-text inference remains limited. |
| Vendor evidence | Up to four CNAME hops with explicit incompleteness, loop/timeout handling, and separate DNS/header evidence. Added a named Fastly header signature without promoting generic cache headers. | Live evidence covers Cloudflare response markers and Fastly DNS aliases; other vendors/products still need labeled deployments. |
| Page-level access | `--page` retains the supplied path; robots checks use that path. Schema `0.3.0` records `target_url`; analysis compares like pages. Public exports remove URL credentials, queries, and fragments. | HTTP authentication/payment statuses and visible markers are not a general login/paywall detector. The publisher preview case remained unavailable. |

The [bot catalog](../src/web_openness/data/bots.json) cites Cloudflare's reference and Google's separate Google-Extended policy token. Updates are proposed with [the updater](../scripts/update_bot_catalog.py), then reviewed before adoption. Raw snapshots are private; URL sanitization does not anonymize arbitrary text or sensitive URL paths.

## Live test results

**37 direct HTTP requests across nine page cases on eight origins.** One target ran at a time, with a five-second configured per-domain minimum, six-attempt cap per case, 500 KB response cap, and no retries. DNS/TLS checks also ran. Browser rendering, archive queries, logins, challenge solving, and access bypasses were disabled.

The saved timestamps exposed one pacing exception: GNU's four-second robots directive lowered one interval to 4.29 seconds. The client now keeps the larger of the configured minimum and the site's directive; regression tests cover both shorter and longer directives. No additional website requests were made to retest this fix.

| Cases | What the inputs established |
| --- | --- |
| Python homepage and documentation | RSS links, JSON-LD types, OpenSearch, canonical links, crawler rules, and a seven-entry URL sitemap. |
| Simon Willison's blog | Atom discovery and a named assistant policy; its oversized sitemap remained an error, not an absence. |
| MDN article | Article-specific metadata, manifest/OpenSearch/RSS links, and a ten-child sitemap index. Its `name="og:…"` tags exposed a parser miss. |
| GNU gettext | An explicit `rel=license` link, a numeric crawl delay, and named crawler exclusions. Its HTTP sitemap was not fetched using HTTPS-origin permission. |
| HTTPBin 401 and 402 | Controlled live authentication/payment responses. These are protocol tests, not real-world login/paywall validation. |
| Nature subscription-preview candidate | Named AI crawler exclusions were readable. The article redirected to an origin without established permission; collection stopped there. Paywall validation remains unavailable. |
| Example Domain | A one-off small negative case. Removed from future targets after its page requested not relying on the service for testing. |

The initial 125 comparisons produced **123 matches and two mismatches**: the MDN parser bug and one label-encoding error (`false` authentication evidence uses `no_evidence`, not `observed`). Both are retained in the [original report](../validation/results-2026-11-28-original.json). The label correction is documented, not silently discarded.

After fixing the parser, saved page metadata was reprocessed **offline**, without another website request. Together with the supplement and independent DNS checks, the final record has **148 comparisons: 147 matches, one unavailable**, covering 35 fields. Of these, 34 fields have matches. Some comparisons check correct error/skip behavior; this is not an accuracy percentage or a representative sample.

- [Core labels](../validation/labels-2026-11-28.json) and [offline recheck](../validation/results-2026-11-28-rechecked.json)
- [Supplement labels](../validation/labels-2026-11-28-supplement.json) and [results](../validation/results-2026-11-28-supplement.json)
- [Independent DNS labels](../validation/labels-2026-11-28-dns.json) and [results](../validation/results-2026-11-28-dns.json)

Reports include input-label hashes and collector-source fingerprints. Raw response captures remain under ignored `data/validation/`; only reviewed labels/results are repository artifacts. Each label states its evidence. Live checks are manual, never scheduled or run in CI.

## Repeating a small check

Use a new output directory and select only the cases needed. Recheck the site's current policy before reusing a case; yesterday's feature is not today's ground truth.

```bash
uv run python scripts/capture_validation.py --case python --case python-docs \
  --output data/validation/NEW_DATE
```

Inspect the `*-inputs.json` files before opening predictions. Record fresh labels, then compare them using `scripts/compare_validation.py`. Old labels describe old responses; do not carry volatile titles/counts forward as permanent expectations. `scripts/recheck_metadata.py` reparses saved metadata without network traffic.

For a selected page:

```bash
uv run web-openness scan --page https://docs.python.org/3/ \
  --request-delay 5 --request-budget 6
```

Legacy `homepage_*` field names describe the selected page in this explicit mode. Always keep `target_url` with results. Optional browser requests now require known same-origin robots permission; denied third-party assets can make rendering incomplete.

## Next validation gaps

Prioritize a live JSON Feed example, varied license declarations, and separately labeled Akamai/F5/TollBit deployments. Then obtain permitted, page-specific free/login/paywall examples. Do not certify active barriers from scripts or selectors alone. TLS failure modes, geographic comparisons, policy-language interpretation, archive behavior, and most vendor feature settings remain unvalidated.

Offline fixtures cover malformed inputs, wildcard/specific crawler rules, CNAME loops/caps, unavailable jobs, privacy, and browser shutdown errors. Two real Chromium tests use only a local fixture server: hidden versus visible markers, and transfer-limit shutdown. Passing tests is not a bug-free guarantee.
