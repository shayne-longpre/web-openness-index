# What are the first 1,000 domains?

**615 have evidence for both a function and a topic.** Function asks what the service does; topic asks what it covers. For example, Everyday Health publishes articles about health, while NIST is a government agency working on science. These are broad labels for analysis, not checks of today's homepage or its openness.

| Likely use of the sampled domain | Domains | Both labels | Coverage |
| --- | ---: | ---: | ---: |
| Public-facing site or app | 624 | 512 | 82% |
| Infrastructure, e.g. login or file delivery | 201 | 84 | 42% |
| Shared hosting or service | 28 | 19 | 68% |
| Unidentified | 147 | 0 | — |
| **All** | **1,000** | **615** | **61.5%** |

The [original draw](study.md) had only three exact-host function labels and 176 historical domain topics. We kept every host, rank and selection probability. Support drops from **234/334** in the first 1,000 ranks to **210/333** in the next 9,000 and **171/333** in the remaining 90,000. Giving each group its actual share of the 100,000-domain frame puts estimated coverage at **52.6%**. Neither figure measures accuracy.

## How much evidence is there?

- **322 with a role reference.** A linked source describes the service; 34 also have directory support. Documentation about a service namespace does not tell us what its root returns or what individual tenants publish.
- **293 with directory agreement only.** A first-pass classification matches a specific directory class, a university record or reviewed tags that support both dimensions. “Technology,” a brand match or an owner alone is insufficient.
- **385 left out of labeled comparisons.** There are 220 plausible but weak or disputed pairs, 18 historical names or aliases and 147 unidentified domains. Reports keep them in `unknown`. Read the status, not the proposed labels alone.

These were model-assisted reviews of public records, not independent human annotations. For a cross-check, we took a seeded sample of 108 of the first 420 supported public sites, before using Wikidata to fill gaps. Of 70 with English descriptions, **56 were broadly compatible** and **14 inconclusive**; 38 had no match. For example, “television station” doesn't settle whether news is its primary subject. This is a check for obvious contradictions, not a precision estimate. Sources may share information.

## Use the labels

With the [local catalog](site-catalog.md) in place, run the first command **before** collection. The second needs saved results. Neither sends website requests.

```sh
uv run python scripts/study.py --labels validation/wave-1-labels.jsonl plan data/catalogs/labeled.json --size 1000 --seed wave-v1
uv run python scripts/study.py report SNAPSHOTS --plan data/catalogs/labeled.json --by reviewed_function --weights equal
```

Use `reviewed_topic` for subject, `label_status` for evidence or `candidate_kind` for likely use. Add `--reference-only` to a reviewed function or topic report to move directory-only pairs into `unknown` without dropping anyone. The plan pins the label file by hash. Historical catalog labels remain separate. [Annotations](../validation/wave-1-labels.jsonl) · [Counts, hashes and cross-check records](../validation/wave-1-review.json) · [Matching rules](../src/web_openness/domain_labels.py).

**Before dispatch:** review eligibility separately. Never substitute easier sites, infer a block from missing data, or treat a shared host as one publication. At collection time, compare labels with page titles and structured metadata from the planned requests. Retain discrepancies alongside the frozen labels. For publication, compare the 322 reference-backed cases with the broader set and report unknowns by rank.

## First-wave collection

This one-off diagnostic keeps all 1,000 entries. We set aside 36 possible adult-content domains for offline review. Each other host can receive two anonymous HTTPS requests: `robots.txt`, then the exact homepage if permitted. A 404 or 410 means no rules file. Redirects, ambiguous challenges and failed checks stay unknown. No redirects, retries, sign-ins, scripts, articles or paid content. A homepage is not a test of an article paywall.

**Read the run.** The private folder `data/validation/wave-1/` contains `progress.md` (refreshed every ten records and at exit), `coverage.json` (counts by rank), `results.jsonl` (one reduced record per completed entry) and `augmented-plan.json` (provisional additions). Keep captures, logs and raw metadata local. The retained headers cover only part of the provider and authentication checks. Missing markers do not establish absence.

**Interpret new labels.** Require an exact-root structured declaration supporting both fields, or matching distinct metadata cues. One title or a partial match is a hint. Preserve conflicts for review. Use the frozen plan for the baseline and the augmented copy for sensitivity analysis. Homepage availability affects which labels improve; compare unknowns by rank before drawing conclusions.

```sh
uv run python scripts/wave_audit.py data/catalogs/wave-1-reviewed.json data/validation/wave-1
uv run python scripts/study.py report data/validation/wave-1/results.jsonl --plan data/validation/wave-1/augmented-plan.json --by reviewed_function --weights equal
```

**Operate the run.** [Collection](../scripts/first_wave.py) checks the exact local plan digest, cease list and public addresses. Review five entries, then 25, before proceeding to 1,000 with `--through`. Never reset existing captures. Three workers share one dispatch clock. After 95 entries, we increased the global interval from 2.5 to 2.75 seconds and anchored it after the last opt-out check. Wait at least ten seconds per host; honor longer delays or defer. A 429 pauses dispatch for a minute. A second in one invocation or ten consecutive visits without an HTTP status stops the run.

Create `data/validation/wave-1/STOP` to pause; review any rate limits and opt-outs before resuming. The collector skips prior claims, including partial records. Once stopped, `uv run python scripts/wave_report.py` rebuilds the reports **without network access**. Use the read-only audit above while collection is active.

## Redirect recovery

The original wave recorded all 1,000 entries. We could interpret crawler rules for **235** domains (206 files, 29 confirmed absent) and read complete homepage HTML for **141**. The collector saw 405 rules redirects and 44 homepage redirects. It saved the status but not the destination. Five names cross a public or private suffix boundary when adding www; one response had no usable redirect. The [narrow follow-up](../scripts/recover_redirects.py) covers only the other **443** domains.

We recheck the sampled host’s rules first. Follow at most one redirect: HTTPS between the bare name and its own www, or a limited homepage path such as `/fr/`. A redirected rules file must still be `/robots.txt`. The destination host gets its own policy check, connection and label evidence. A rules redirect to www lets us measure the www homepage if allowed; it does **not** establish that the original homepage redirects there. No queries, credentials, arbitrary paths, other tenants, automatic retries or second hops. Budget: at most four requests across both hosts, with the same shared pacing and stop controls.

Read `data/validation/wave-1-redirects/progress.md` for changes over the original 1,000. The [report](../scripts/recovery_report.py) counts each domain at most once per measure, separates other hosts and landing paths, and keeps the first wave unchanged. Its `recovered.jsonl` records observations under the host actually measured. Never substitute a www policy for a missing bare-host decision. An unknown result is not evidence of refusal.

The two runs share a lock. A `STOP` file in either directory pauses recovery. Check the cause before resuming. Completed captures are never requested again; an incomplete claim needs manual inspection. Future captures retain only [validated, non-sensitive destinations](../src/web_openness/redirects.py), not raw Location headers.

## Recovering missing pages · December 18, 2026

We kept all 1,000 sampled domains. Each counts once per row, without weighting.
The rows overlap: reading a rules file does not mean we saw the homepage.

| Evidence | First pass | Redirect pass | Targeted fixes | Final review |
| --- | ---: | ---: | ---: | ---: |
| Any reply, including errors and redirects | 693 | 693 | 702 | 708 |
| Crawler rules read or file confirmed missing | 235 | 488 | 531 | 538 |
| Complete homepage or landing HTML | 141 | 309 | 375 | 381 |

**Of 624 likely sites or apps, 578 replied, 466 yielded a rules result and 347 returned
complete HTML.** Of those pages, 323 had at least 50 letters or digits outside scripts
and other excluded markup. Menus can count; this is not evidence of free article access.
Of 232 pages measured at an alternate host across the full sample, four conflicted with
the sampled domain's labels. No classifications were silently replaced.

Why the other 277 likely sites lack complete pages:

| Last outcome | Sites | What we know |
| --- | ---: | --- |
| Redirect | 91 | We stopped at a navigation boundary. This is not a refusal. |
| Page restriction | 60 | 40 challenges and 20 plain 403 responses to the page request. |
| Rules file restriction | 45 | 14 challenges and 31 plain 403s. No inference about page access. |
| Crawler exclusion | 12 | The site's wildcard rules disallowed our target. |
| Held offline | 12 | Intentionally not visited. |
| Inconclusive | 57 | 38 lookup or connection failures, 14 HTML responses instead of rules, three other HTTP errors and two partial pages. |

The [final review](../scripts/wave_review.py) checked only 112 of the 283 previous gaps.
We sent 164 requests, at least 2.75 seconds apart globally and 10 seconds within a site.
One site requested a ten-minute gap; we waited 600.26 seconds. No site returned 429.
Of 94 original redirects, two yielded complete pages, one a partial page, one an exclusion
and 90 another redirect or an unusable destination. Of those 90, 41 changed sites and
14 moved to another subdomain. We did not follow them. The other four new complete pages
came from non-redirect gaps.

The [50-case audit](../validation/wave-1-miss-audit.md) separates failures from restrictions.
An address lookup failed for some names before any web request. Of 175 [rechecked](../scripts/wave_dns.py)
through the system resolver, 167 had no address, six returned a non-public address and two timed out.
These are later observations, not reconstructed causes.

The [follow-up](../scripts/wave_followup.py) keeps the first two passes intact. We reviewed 88
misses: 20 saved landing paths, 15 directory-listed roots, 11 partial pages, two deferred visits,
one recognizable text policy and 39 more addresses from Chrome browsing data. The first five
tested one example of each initial fix. No completed homepage, refusal or challenge qualified.
Every new address starts with its own rules. A restriction on the path stops the visit.
We logged 170 requests, no rate-limit responses (429) and no repeat of an already complete
homepage. Minimum gaps were 2.75 seconds globally and 10 seconds within a site.

**Which address?** The [Chrome UX Report](https://developer.chrome.com/docs/crux/methodology/)
records eligible visits from Chrome users. We joined the [November 2026 top million export](https://github.com/crissyfield/crux-dumps/tree/main/2026/11)
locally: 492 sample names matched exactly one HTTPS address (bare or www), 24 matched both.
After the final review, we measured rules at 371 of the 492 exact addresses and complete HTML at 281.
These are origin matches, not proof of current access or a traffic share. Keep both-address
cases separate; never infer that an unlisted site is offline. For the next wave, freeze the
preferred address **before** collection and compare this group against the full ranked sample.

The remaining Chrome rank bands add 177 addresses but only **121 new domains**:
43 already had another address in the top million. The full export matches 637 of our
1,000 names (557 single addresses, 80 with both). We also drew a separate
[1,000-domain Chrome sample](crux-sample.md) for a separate, screened pilot.

**Which tools?** [HTTPX](https://www.python-httpx.org/quickstart/#redirection-and-history)
handles HTTP and TLS. [Protego](https://docs.scrapy.org/en/latest/topics/downloader-middleware.html#robotstxtmiddleware)
is also Scrapy's default rules parser; we extend it for named products and exact paths.
[tldextract](https://github.com/john-kurkowski/tldextract) separates registrants and hosted tenants.
Scrapy can schedule requests, redirect and retry. Switching frameworks would still require our
evidence records, safety checks and decision about which addresses represent the same site.

**Limits.** This study is narrower than [general robots redirect guidance](https://www.rfc-editor.org/rfc/rfc9309.html#section-2.3.1.2).
Only approved HTTPS root, language, index or home paths on the same bare/www pair qualify.
Rules redirects must preserve `/robots.txt`. At most five redirects and eight requests per
follow-up, no automatic retries. Stop on loops, unknown rules, challenges or an opt-out.
Store a reason for rejected destinations, not arbitrary URL parameters. We cannot retrospectively
recover discarded addresses. The response limit rose from 1.5 to 4 MB only for prior partials,
then to 6 MB on two still-truncated pages. CNN and AOL remained incomplete. For both, we
retained positive metadata from a verified, closed HTML head, never a finding of absence.

**Reproduce locally.** The first two runs, original directory files and address-check receipts
are private. Place the seven noncumulative `*.txt.xz` rank bands through 1,000,000 in
`data/catalogs/crux-202611/`. The [offline join](../scripts/site_frame.py) checks their combined
hash. Run `uv run python scripts/wave_followup.py` **without arguments** to rebuild
`data/validation/wave-1-followup/outcomes.md` and the per-domain `outcomes.jsonl` offline.
Only explicit `--through` stages (5, 49, 88) dispatch requests. Use the same lock, delay and
stop rules as above; a `STOP` in the follow-up directory also pauses it.

For the final review, [match the remaining Chrome bands](../scripts/site_frame.py) once.
Then run `uv run python scripts/wave_review.py` without arguments followed by
`uv run python scripts/access_outcomes.py`. Both read existing captures only.
See `data/validation/wave-1-review/outcomes.md` for all names, `access.md` for the
site gaps and `pages.jsonl` for source-text and label checks. Keep these files private.

## Source notes · December 17, 2026

- [Dir Bear Domain Index](https://huggingface.co/datasets/directorybear/bear-rank-1m/tree/15f8fec77de59561c856b36ed9dfa3cbaa9dee8f), [Dir Bear](https://dirbear.com), September 2026, [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/): 855 exact matches, including 161 “General.” Categories and selected tags were mapped to our taxonomy. [Hipo university domains](https://github.com/Hipo/university-domains-list/tree/90b1067126ef2726fb087b965dae5991a5a9777b): 22 exact matches. Counts overlap.
- [Wikidata official websites](https://www.wikidata.org/wiki/Property:P856) can be historical. We looked up homepage URL variants, including www, retained competing items and reviewed the descriptions. A separate pass on 192 candidates supplied 58 additional references. [Ghostery TrackerDB](https://github.com/ghostery/trackerdb/tree/f8f81f2d2e75c78fbd0c9b3d6f1fc30e19990e4c) links document service roles, not tracking behavior on a page.
- [Cloudflare Radar](reference-sources.md): only one nonempty category in 100 seeded lookups. We did not use popularity buckets to infer function. The optional [Radar](../scripts/radar_audit.py) and [Wikidata](../scripts/wikidata_labels.py) checks contact the named reference providers, not the sampled sites.
