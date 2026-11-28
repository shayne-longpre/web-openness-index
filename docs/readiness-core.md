# First Ready signals — 28 November 2026

Historical first tranche. The [next tranche](readiness-discovery.md) brings the current total to fourteen Ready fields; the counts below describe this earlier run.

**Four fields are Ready for the narrow scopes below.** There are 113 collector fields; 35 now have matching live comparisons. Ready means the documented extraction works on reviewed varied cases, not that every website is supported or that a declaration is truthful.

## Scope and outcome coverage

| Field | Ready scope | Tested alternatives and failure cases |
| --- | --- | --- |
| `human.homepage_status` | Record the final status of a completed page fetch, not whether a person can access its content. | 200/204, 301 without Location, 302 redirect, 304, 401/402/403/404/410/429/451/500/503; denied paths, redirect loops, connection/body failures, response cap. |
| `human.homepage_content_type` | Record the received Content-Type string, or its absence; do not infer the actual format. | Present/absent, charset parameters and case variants; HTML/XHTML/plain text/JSON/lookalike types; the same transport and policy failures. Values retain the existing header-length cap. |
| `metadata.canonical_url` | Extract one unambiguous HTTP(S) canonical from fetched HTML link elements. | Absolute/relative URLs, redirect destination, first base element, empty/invalid base, duplicate/conflicting/invalid declarations, no declaration, non-HTML, truncation and link cap. No HTTP Link-header or JavaScript discovery; the target is not fetched. |
| `metadata.open_graph` | Detect an `og:*` name/property meta-tag marker in fetched HTML. | Both attribute forms; absent markers, text/comment/script lookalikes, inert template/textarea/title contents, unavailable and truncated pages. This does not validate a complete Open Graph document or its preview. |

HTTP fetch failures remain `error`, even if partial response headers arrived; the request record retains that partial evidence. A robots stop is `skipped`, not absent. A complete page with no matching declaration is `no_evidence`. Canonical conflicts, malformed URLs and incomplete link results are `error`, not a guessed winner.

HTML extraction supports UTF-8 and HTTP-declared charsets, not browser encoding sniffing, JavaScript execution, or full HTML5 error recovery. An explicit positive Open Graph marker survives truncation; a canonical result does not, because a conflicting declaration may follow. These limits are part of the Ready scope, not hidden exceptions.

Two further fields improved but remain **MVP**:

- **Feed links:** offline coverage includes RSS, Atom, JSON Feed, case/parameters, relative/base URLs, deduplication, misleading JSON alternates, invalid URLs and incomplete lists. Live evidence includes multiple RSS/Atom publishers and negatives, but no positive `application/feed+json` declaration. Generic `application/json` is intentionally not enough to identify a feed without fetching it.
- **HTML language:** live values include `en`, `en-US`, `en-gb`, `fr`, and an absent attribute. Tests distinguish root, descendant, empty and missing declarations. A second independent negative website is still needed under our minimum case rule.

## Were the tests meaningful?

The earlier suite was useful but insufficient: many tests supplied HTML directly to a probe, bypassing fetching and decoding. This tranche uses three complementary checks:

1. **Outcome matrix:** [collection tests](../tests/test_core_collection.py) run the actual scanner/client/probes with a deterministic HTTP transport. Expectations are explicit, not calculated by the detector. They assert values, outcomes, evidence and exact requested URLs. Thirteen of the first 25 cases failed before the fixes.
2. **Real HTTP:** [local-server tests](../tests/test_http_local.py) send bytes through HTTPX, not a mock response. They cover redirects, gzip, HTTP charset decoding, premature connection closure, truncation, policy stops, snapshot persistence and CSV exports. They caught a double-decompression error introduced during the charset fix. A test-only exception permits exactly the fixture's loopback origin; production network safeguards are unchanged.
3. **Website evidence:** [66 explicit labels](../validation/labels-2026-11-28-core.json) were compared with full scanner replays of 11 saved page cases. All 66 matched. The [report](../validation/results-2026-11-28-core.json) identifies this as offline replay, not another live crawl. Reconstructed bodies must match their original hashes; replay cannot make network calls or substitute a missing response.

Three in-memory fault injections were also caught by the matrix: treating arbitrary JSON alternates as feeds, ignoring the HTTP charset, and ignoring the document base URL. No mutated code was saved. This is a targeted sensitivity check, not a comprehensive mutation score.

The final local suite passed **323 tests**, including 21 real HTTP and two browser tests on loopback. Formatting, lint, types and schema checks also passed. No dependency was added; runtime changes are confined to response decoding, HTML eligibility and metadata extraction.

The labels were made by the review author from headers/markup before comparison—not by a second human annotator. Independent human review is still valuable. These hand-selected cases do not estimate population accuracy. The previous reports remain unchanged, including their mismatches and unavailable publisher case.

## Laptop traffic

**Six new website requests: robots.txt and one page each on Daring Fireball, JSON Feed, and GNU's French homepage.** They ran sequentially with five-second minimum spacing, no retries, 500 KB response caps, and no browser, DNS/TLS feature probes, sitemap/feed fetching, login, or bypass. Ordinary DNS/TLS needed to establish HTTPS still occurs. Eight older page cases were reused without contacting those sites, including Example Domain, which must not be fetched again for this project.

The two JSON Feed candidates did not advertise the expected typed JSON link. We kept those observations rather than guessing or repeatedly trying sites. The new Ready fields use the varied existing evidence; feed discovery stays MVP until that missing case is checked.

## Repeat without visiting websites

```bash
WOI_HTTP_TESTS=1 uv run pytest tests/test_http_local.py
uv run pytest tests/test_core_collection.py tests/test_signal_docs.py
```

CI runs the local HTTP suite; it never runs external crawls. Maintainers with the private captures can replay them with `scripts/replay_validation.py`, then compare using `scripts/compare_validation.py`. The public repository contains labels/results, not whole captured pages.

For a future small live check, use `scripts/capture_validation.py --page-only` with an explicitly reviewed case list and a new ignored output directory. It permits at most three attempts per case, including robots and redirects. Do not rerun all old targets to check one new parser case.

## Next

Find one current, explicitly typed JSON Feed declaration and a second missing-language page. Then test the two sitemap document types and invalid/empty/oversized cases against independently inspected inputs. Keep vendor attribution and real login/paywall detection below Ready until their own taxonomies and labeled examples are covered.

Reference scopes: [HTML link relations](https://html.spec.whatwg.org/multipage/links.html), [canonical relation](https://www.rfc-editor.org/rfc/rfc6596), [JSON Feed discovery](https://www.jsonfeed.org/version/1.1/#discovery). None requires assuming that an advertised target works.
