# Ten more Ready fields — 28 November 2026

**Fourteen of 113 fields are now Ready within defined scopes; 36 have matching live comparisons.** The readable progress page calls Ready **Complete**. This means the specified extraction passed varied checks, not that every site works or that we measured overall openness.

## What the tests do, in plain English

1. **Give the reader tricky examples.** Feed in rules, pages and XML with known answers: allowed and forbidden paths, missing declarations, conflicting tags, malformed files, and misleading lookalikes.
2. **Run the real scanner against a tiny website on this laptop.** It sends actual HTTP requests, follows allowed redirects, decompresses responses and saves results. We check the results and exactly which URLs it requested. A failed or blocked request must not turn into “nothing here.” The browser tests also run locally.
3. **Check examples from real websites.** Inspect the saved raw rules, headers and markup, write expected answers, then replay those same responses through the scanner. This tests the collection path without asking the websites again. Replays do not retest today's network or the full browser experience.

These layers complement each other. Invented examples cover rare failures; real examples expose assumptions about actual sites. Neither gives a population-wide accuracy estimate. Labels were inspected separately from predictions by the review author, not by a second independent human annotator. A student's independent check would strengthen them.

## New Complete scopes and possible answers

| Field | What is Complete | Range checked |
| --- | --- | --- |
| `crawler.robots_status` | The received status of a completed robots request. | Live 200/404; local 200/404/410/403/429/500, HTML fallback, truncation and disconnect. A status is not permission. |
| `crawler.user_agents` | Extract and deduplicate declared bot tokens, lowercased. | Named bots, wildcard, several groups, no tokens, missing file, comments, case differences and leading UTF-8 marker. Not a claim to identify every AI company. |
| `crawler.declared_path_policies` | Evaluate each declared token's rules at the selected page URL using Protego. | Allow/deny/empty mapping; named-group override, group merge, longest match, equal-length allow, case-sensitive paths, wildcards, terminal `$`, query strings and encoded paths. No bot impersonation or test of enforcement. |
| `crawler.sitemaps` | Read the sorted unique sitemap declarations in robots.txt. | One/multiple/no URLs, duplicate directives, comments and missing file. A declaration does not mean the destination works. |
| `metadata.sitemap_status` | The status returned for one selected sitemap candidate. | Live 200/404; local 403/410/429/500 and transport failure. |
| `metadata.sitemap_exists` | Recognize the checked candidate's bounded XML structure. | Page list, index, empty list, not-found, malformed/foreign XML, HTML fallback, blocked and truncated responses. Not full schema validation or a search of every candidate. |
| `metadata.sitemap_document_type` | Distinguish a page list (`urlset`) from a sitemap index (`sitemapindex`). | Both roots, namespace prefixes, legacy no-namespace XML, rejected wrong namespace/case and malformed input. |
| `metadata.sitemap_url_count` | Count direct URL entries in that document. | Live counts 0/7/12; local empty lists and extension/nested lookalikes. Counts entries, not valid or unique pages. |
| `metadata.sitemap_child_sitemap_count` | Count direct child-sitemap entries in that document. | Live counts 0/10; local empty/multiple entries. No child sitemap is downloaded. |
| `metadata.html_language` | Read the first HTML root element's language declaration. | Live `en`, `en-US`, `fr` and two absent declarations; local empty root, nested language, duplicate root, unavailable/truncated pages and declared charset. No language detection or tag-validity check. |

The [first four Complete fields](readiness-core.md) cover page status, Content-Type, canonical URL and Open Graph markers. All fields can be unavailable: **not found**, **skipped** and **failed** must remain distinct. Numeric zero is a valid count, not missing data.

Sitemap scope follows the [published XML structure](https://www.sitemaps.org/protocol.html), with legacy no-namespace files accepted. Input must be UTF-8, within the size cap, and free of DTD/entity declarations. Only the first sorted advertised candidate, or `/sitemap.xml` as fallback, is checked. Cross-origin and robots-disallowed candidates are skipped; child files and listed pages are never fetched. An empty recognized root is accepted; individual `loc` values are not validated.

## Which websites, and why?

The latest comparisons use these recorded URLs, not a random sample. Positive and negative examples concern particular fields, not whether a whole website is “open.”

| Website / response | What it contributes | Traffic this tranche |
| --- | --- | --- |
| [Python](https://www.python.org/) | Several named crawler groups; allowed and disallowed bot rules; English declaration; missing sitemap. | Saved responses only |
| [Python docs](https://docs.python.org/3/) | Advertised sitemap with seven direct page entries, including extension markup. | Saved responses only |
| [MDN](https://developer.mozilla.org/en-US/docs/Web/HTTP) | Wildcard crawler rules; index with ten child sitemaps; regional English declaration. | Saved responses only |
| [Daring Fireball](https://daringfireball.net/) | A named bot denied at the root; no sitemap declaration. | Saved responses only |
| [Nature](https://www.nature.com/) | Named AI-related denials and a news sitemap with twelve direct entries. The unavailable article is not counted as a successful page validation. | Saved robots/sitemap only |
| [GNU French page](https://www.gnu.org/home.fr.html) | French language declaration. | Saved responses only |
| [JSON Feed](https://www.jsonfeed.org/) | A complete page with no root language declaration. It is not a positive test for an advertised JSON Feed link. | Saved responses only |
| [HTTPBin](https://httpbin.org/html) | A second missing-language example from a public HTTP test service; saved authentication/404 responses also provide negative discovery cases. | **2 requests:** robots.txt and `/html` |
| [Sitemaps.org](https://www.sitemaps.org/robots.txt) | Sitemap-only rules: a sitemap URL but no named bot groups. | **1 request:** robots.txt only |
| Example Domain | Previously captured 404 responses for robots and sitemap. | Saved responses only; no new visit |

Earlier checks also used [Simon Willison's site](https://simonwillison.net/) for HTML/feed metadata and the sites listed in the [first report](readiness-core.md). A fresh visit may differ; these are dated evidence, not permanent facts about the sites.

## Evidence and rigor

- **3 new requests total:** one at Sitemaps.org, two at HTTPBin, at least five seconds apart on the same host. No retry, external browser session, child-sitemap fetch, login, or challenge interaction.
- [60 matching discovery comparisons](../validation/results-2026-11-28-discovery.json) across nine fields and eight cases; [5 matching language comparisons](../validation/results-2026-11-28-language.json) across five cases. These are overlapping observations, not 65 independent sites.
- [Discovery labels](../validation/labels-2026-11-28-discovery.json) came from raw directive inspection and separate DOM counts; [language labels](../validation/labels-2026-11-28-language.json) came from root tags. Replays reject bodies that do not reproduce the captured byte hash and cannot fall back to the network.
- [Parser and scanner matrix](../tests/test_discovery_contracts.py): 33 new cases. Nine initially failed, revealing lost first bot tokens, incorrect XML namespace/case handling and inconclusive sitemap statuses treated as absence. Those regressions now pass.
- [Real HTTP tests](../tests/test_http_local.py): compressed sitemaps, saved-snapshot round trips, exact request counts, policy denial and incomplete collection. The test-only loopback exception is restricted to that fixture's exact origin; production URL safety is unchanged.

Saved live responses test actual website formats but use a replay transport. Local wire tests exercise the real HTTP client but not real DNS, TLS, geography, rate-limit reputation or a site's changing defenses. Synthetic tests cover more rule combinations than the live sample. The first index-positive live case is MDN; local fixtures cover empty and multi-entry indices. This is bounded protocol extraction, not a claim of exhaustive ecosystem coverage.

Run the entire offline suite, including local HTTP and Chromium fixtures:

```bash
WOI_HTTP_TESTS=1 WOI_BROWSER_TESTS=1 uv run pytest
```

CI runs both opt-in fixture suites explicitly. Website captures stay out of CI; raw bodies stay in ignored local storage. Published labels and comparison reports contain only the evidence needed to inspect the result.

The complete local run passed **375 tests**: 34 real HTTP fixture cases, two scanner-browser cases, two review-page browser checks, and the remaining offline unit/integration checks. Formatting, lint, types and schema consistency also passed. The readable page is checked at desktop and phone widths, including filters, keyboard disclosure, internal links and absence of external requests.

## Next

1. Find an independently inspected page advertising `application/feed+json`; RSS/Atom coverage alone cannot complete the feed field.
2. Validate exact response-header extraction and selected HTML declarations before broad vendor detection. These have clear expected values and cheap tests.
3. Add independent human labels for consent, login and payment barriers. A script or button is not proof access is blocked; those fields remain hints.
4. Keep the external bot catalog versioned and review unknown names. Category freshness is separate from correctly reading robots rules.

## Updating the progress page

Edit [signals.md](signals.md) for scope and maturity, and [signal-guide.json](signal-guide.json) for human-readable questions, access tags and possible answers. Build with `node scripts/build_review_html.mjs` (requires the build-time `marked` package). Open **docs/web-openness-review.html**, not the template under scripts. The output works offline with no assets, analytics or runtime dependencies; its counts and access matrix are derived from the catalog.
