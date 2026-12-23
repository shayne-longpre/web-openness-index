# Chrome comparison sample

This describes the initial collection. The [three-stage follow-up](pilot.md) adds
selected content pages, DNS, offline browser observations and a separate archive comparison.

**1,000 domains drawn; 510 initially cleared.** The [current scorecard](../validation/chrome-update.md) includes subsequent review and follow-up across the full draw. Chrome's public data supplied
the addresses. In the first pass, our identified research crawler requested only the rules file and, when
permitted, the homepage or an approved landing page. No browser history, sign-ins or
JavaScript. This sample does not replace missing [Tranco sites](domain-review.md).

| Decision | Domains |
| --- | ---: |
| Cleared for this pilot | 510 |
| Archive-only: possible adult or sensitive material | 175 |
| Already sampled or visited in earlier work | 42 |
| Not cleared: uncertain identity, sensitive portals, betting or download sites | 273 |

Each name counts once. Holds are precautions, not findings about a site. Screening
changes the mix, so do not extrapolate the live percentages to all 1,000 or to the web.

## How the addresses were selected

Only 29 domains overlap, and just nine use the same starting address. Eight have a reviewed
function and topic at that exact host. Including destinations reached by redirects, the first
three collection passes recorded 26 replies, 25 rules results and 15 complete homepages at
the chosen addresses. These counts cannot estimate the new panel's openness.

We used the first 100,000 origins in the [November 2026 CrUX export](https://github.com/crissyfield/crux-dumps/tree/main/2026/11).
Only published HTTPS bare or www addresses qualify. Group by registrant, respecting private
hosting boundaries. Within those 100,000 origins, 978 sampled domains had one address and
22 had both. Choose the more popular bucket, breaking two ties in favor of the bare address.
Preserve both in the manifest. Lower-ranked alternate addresses do not change the draw.

| Source rank band | Eligible domains | Drawn | Inclusion probability |
| --- | ---: | ---: | ---: |
| 1–1,000 | 669 | 334 | 334 / 669 |
| 1,001–10,000 | 6,184 | 333 | 333 / 6,184 |
| 10,001–100,000 | 57,235 | 333 | 333 / 57,235 |

CrUX reports rank **buckets**, not exact ranks or visits. The seeded draw uses whole buckets
and the same quotas as Tranco. Selection weights describe the original draw only.
This frame omits less popular origins, sites available only on other subdomains and sites
missing from Chrome's data. Browser use is not proof of access for an automated visitor.

Run [the offline script](../scripts/crux_sample.py) with the pinned local CrUX files,
review records, community archive and three first-wave captures. It creates
`data/catalogs/crux-wave-1-v2.json` and `data/validation/crux-wave-1-coverage-v2.json` once.
Seed: `crux-202611-wave-1`. The source and result hashes are recorded locally.

## Running and checking the pilot

The [runner](../scripts/crux_pilot.py) checks the sample and a separate, local review
file against their hashes. The original draw stays unchanged. The nested community lists
and earlier holds identified 55 archive-only cases; a second offline screen identified 120
more. Decisions apply only to this draw. All three rank bands are interleaved.

The first receipt writer failed on missing source metadata. Four empty claims remain
marked interrupted, outside the attempted-site counts. They may have sent requests;
the [separate recovery pass](pilot.md) kept those claims and made one new attempt each.
The corrected five- and 25-site checks passed. The latter produced
25 replies, 19 interpretable rules files and 17 complete pages in 44 recorded requests.

Read `data/validation/crux-wave-1/progress.md` while the pilot runs. It refreshes every
five records and at exit. The [report](../scripts/pilot_report.py) distinguishes the chosen
host from bare/www redirects. The bot table uses only parsed files on the chosen host and
applies wildcard rules to unnamed bots. It measures stated rules, not enforcement.

Use the local `STOP` file in that directory to pause. Keep interrupted claims. A 429
pauses dispatch for a minute; two rate limits or ten consecutive visits without an HTTP
status stop the run. The minimum gaps are 2.75 seconds overall and ten seconds per site.
Longer rules apply or the visit is deferred. No retries, at most five requests per site.

With the worker stopped, `uv run python scripts/crux_pilot.py` rebuilds the reports
offline. Only explicit `--through 5`, `--through 25` and `--through 1000` stages can
dispatch; the last means every remaining cleared entry, not 1,000 requests. Keep the
screening decisions, captures and logs private.
