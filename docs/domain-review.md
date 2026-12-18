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

## Source notes · December 17, 2026

- [Dir Bear Domain Index](https://huggingface.co/datasets/directorybear/bear-rank-1m/tree/15f8fec77de59561c856b36ed9dfa3cbaa9dee8f), [Dir Bear](https://dirbear.com), September 2026, [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/): 855 exact matches, including 161 “General.” Categories and selected tags were mapped to our taxonomy. [Hipo university domains](https://github.com/Hipo/university-domains-list/tree/90b1067126ef2726fb087b965dae5991a5a9777b): 22 exact matches. Counts overlap.
- [Wikidata official websites](https://www.wikidata.org/wiki/Property:P856) can be historical. We looked up homepage URL variants, including www, retained competing items and reviewed the descriptions. A separate pass on 192 candidates supplied 58 additional references. [Ghostery TrackerDB](https://github.com/ghostery/trackerdb/tree/f8f81f2d2e75c78fbd0c9b3d6f1fc30e19990e4c) links document service roles, not tracking behavior on a page.
- [Cloudflare Radar](reference-sources.md): only one nonempty category in 100 seeded lookups. We did not use popularity buckets to infer function. The optional [Radar](../scripts/radar_audit.py) and [Wikidata](../scripts/wikidata_labels.py) checks contact the named reference providers, not the sampled sites.
