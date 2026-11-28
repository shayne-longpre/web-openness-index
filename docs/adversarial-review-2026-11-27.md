# Follow-up review — 27 November 2026

Historical review. PR #5 was subsequently merged at the owner's request; see [the 28 November implementation and validation record](validation-2026-11-28.md) for fixes and current counts.

**Recommendation:** revise PR #5 before merging. Keep the existing small Python architecture. Fix collection correctness, then validate a narrow core before adding more fields.

This review covers the collector, probe boundaries, storage, exports, tests, and the collaborator's open PR. Results below describe the local working copy based on `06911a5`, now identifying as collector `0.2.1`; they are not a released commit. The [original review](review-2026-11.md) covers Abigail's findings and earlier detector fixes.

## Why the table looked mostly unimplemented

There are **110 fields with code, two with a small independent live baseline, and zero certified Ready**. The earlier table called live validation “Implemented.” That heading was confusing; the [table](signals.md) now separates **Code exists**, **Live checked**, and **Maturity**.

The substantive gap is real: field coverage grew faster than verification. Offline tests show that chosen fixtures work; smoke runs show that collection executes. Neither establishes accuracy across known positive, negative, and ambiguous websites. Several fields also overstate a narrower observation: a consent script is not a blocking wall, a linked API is not a working API, and a CDN marker does not reveal its private configuration.

The remedy is fewer, well-defined claims and independently labeled cases—not more infrastructure. Diagnostics and aliases should not inflate the number of openness measures.

## PR #5: request changes

[Fix browser validation shutdown](https://github.com/shayne-longpre/web-openness-index/pull/5), by `abigaelkipkorir12`; reviewed head `0e7b9a6d7897338520ecdbea16cc7b0a645e311f`. The PR was open with an empty status-check rollup when checked today. No review or merge was submitted.

The intended fix is useful: transfer limits can close a page while route callbacks are pending. However, the patch also suppresses unrelated failures:

| Finding | Reproduction | Required change |
| --- | --- | --- |
| Unconditional suppression around `route.abort()` hides failure while a page is still open. | Inject an abort error into a denied request on an open page; the PR returns a successful render. | Suppress only the expected closed-target condition; propagate other failures. |
| Suppression around context/browser close hides cleanup failures on successful renders. | Inject each cleanup error separately; both disappear in the PR. | Report unexpected failures and attempt browser cleanup even if context cleanup fails. |
| The shutdown race itself is untested; unrelated formatting obscures the small behavior change. | No tests are included; the exact PR file also fails the project's formatter check. | Add a pending-route/transfer-limit regression, retain error-path tests, and apply the repository formatter. |

[Four adapter tests](../tests/test_playwright_worker.py) pass against the current worker. Run against the exact PR source, one passes and three fail because expected errors are swallowed. These use a fake browser API to isolate error handling; they do not reproduce the intended real-browser race. The existing worker also needs its cleanup structure tightened: a context-close failure currently prevents the subsequent browser-close call. Address both behaviors in the revised PR, then require passing checks before merging.

## Fixes made in this pass

| Defect | Change and regression evidence |
| --- | --- |
| A permitted URL could redirect to a robots-disallowed path or an origin with no established permission. | Direct HTTP now checks permission at every attempt. [Pipeline tests](../tests/test_pipeline.py) cover denied paths, unknown sibling origins, and an allowed redirect with an explicit default port. |
| Robots retrieval could redirect onto a ceased host. | Check the cease list before each direct HTTP destination, including the robots bootstrap. The denied destination never reaches the mocked transport. |
| Exhausting HTTP requests stopped later cached parsers and disabled-probe accounting. | Continue subsequent probes without granting extra requests. The budget regression preserves cached metadata and explicit disabled results. |
| A malformed sitemap URL could abort its entire probe. | Return explicit unavailable/error fields; the malformed-URL regression no longer loses the five sitemap fields. |
| Snapshot writes could replace existing evidence, and constructed path components could escape the output partition. | Atomically publish without overwrite; reject invalid components before creating directories. [Storage tests](../tests/test_storage.py) cover collision preservation and unsafe domain/run IDs. |

Removed duplicated missing-robots and sitemap-result construction. Across the five production modules changed in this pass, the net change is **46 fewer lines**. No new runtime dependencies or framework layers were added. Existing snapshot field names remain compatible; the schema stays `0.2.0`.

The current package/probe/client/runner separation is useful. Keep the resumable runner, request limits, and explicit outcomes. Delete duplicated construction and unsupported claims, not safeguards merely to reduce line count. Retain aliases until a versioned migration can remove them safely.

## Verification

- **226 offline tests pass**, plus formatting, lint, strict type checks, schema consistency, and whitespace checks.
- A fresh three-site canary checked `example.org`, `docs.github.com`, and `developer.mozilla.org`: **19 direct HTTP requests, zero top-level failures**.
- Across 330 field slots: **162 observed, 133 no evidence, 33 skipped, two errors, zero not recorded**. Both errors concern policy-page text truncated at the configured limit; they are not negative findings.
- Browser rendering and archive lookup were disabled; conditional cache checks were enabled. This run establishes execution/accounting on three sites, not new accuracy certification.

Run ID: `d0c76b12-7abe-4c48-891b-ac033c2af01f`. Configuration: concurrency 1, request timeout 10 seconds, domain timeout 60 seconds, checked-in cease list, other defaults. The run used the local workstation's existing network, not a deployed static-IP worker. [Local report](../data/v2-audit/followup-reports/2026-11-27/d0c76b12-7abe-4c48-891b-ac033c2af01f.md) and snapshots are ignored research outputs, not committed fixtures.

Passing these checks does not prove the code is bug-free or detectors reliable on unseen websites.

## Remaining risks

1. **Accounting:** early DNS/safety/time failures can produce no snapshot; some probe exceptions still leave missing keys. Join failed job outcomes into coverage totals. Continuing after budget exhaustion fixes only one part.
2. **URL privacy:** request, redirect, and discovery URLs can retain query strings. Cookie values are excluded from fingerprints, but that does not sanitize URLs. Review/redact sensitive URL components before public export; do not publish raw runs by default.
3. **Optional workers:** the browser shutdown race and third-party robots boundary remain open. Archive pacing is per domain rather than shared across a batch. Keep both opt-in and small.
4. **Detector scope:** the 11-token bot shortlist, small vendor signature sets, single-hop CNAME inspection, homepage-only barriers, and policy-text regexes remain limited. Confidence labels are not measured accuracy.
5. **Bounded evidence:** truncation, blocked requests, and unavailable pages must remain unknown/error rather than absence. Cross-origin direct HTTP is now conservatively refused; supporting it requires retrieving that origin's policy, not weakening the check.

## Next small tranche

| Order | Deliverable | Done when |
| --- | --- | --- |
| 1 | Revise the browser PR; finish failure accounting and a sanitized public-export path. | Shutdown/error tests pass; denied, timed-out, and budget-limited scans remain in denominators; sensitive query values never enter public exports. |
| 2 | Replace the AI shortlist with a small pinned, reviewed bot-category data file; preserve policies for declared tokens. | Source, date, categories, and reuse terms are recorded; unknown tokens survive; fixtures and independently checked sites cover wildcard and token-specific rules. No directory request is needed during each scan. |
| 3 | Validate the inexpensive core: robots declarations, sitemap structure, advertised feeds, explicit metadata, and license links. | Each narrow claim has independent positive/negative or distinct-value cases, raw supporting evidence, recorded mismatches, and offline regression fixtures. Count advertised links as links, not verified services. |
| 4 | Improve vendor evidence: bounded CNAME chains and named header/cookie signatures. | Each claimed provider has varied known cases and misleading-marker negatives; output keeps DNS, response, and product evidence separate. Unknown configuration stays unknown. |
| 5 | Add explicit page-level targets and narrow access-barrier cases. | Tests distinguish a visible marker from blocked content on known free, login-gated, and paywalled pages. Do not log in, solve challenges, or bypass a wall. |

For item 2, Cloudflare's [bot reference](https://developers.cloudflare.com/ai-crawl-control/reference/bots/) supplies useful crawler, assistant, and search categories; its [Radar directory](https://radar.cloudflare.com/bots) is another maintained reference. Review reuse terms and pin the chosen data rather than introducing a live service dependency.

Defer general legal-policy interpretation, domain-wide archive claims, and a composite openness score. They require stronger definitions and evidence, not another quick detector.
