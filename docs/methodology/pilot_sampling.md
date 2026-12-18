# Choosing domains

For the current nested 1k → 10k → 100k plans, page shortlists and reweighting, start with [the study guide](../study.md). The method below is for a manually stratified frame.

Use two lists for different purposes:

1. **Validation cases:** websites chosen because their relevant features are known. Include different implementations and clear negatives. These test detectors, not population prevalence.
2. **Pilot sample:** websites chosen to answer a stated research question. Record how they were selected before collection.

For the first pilot, a small reviewed list is sufficient to find operational problems. There is no evidence-based requirement for a 432-domain sample, fixed strata, or a particular replacement rate; earlier numbers were proposals, not agreed methodology.

## Record with each list

- Source, date, license, and inclusion/exclusion rules.
- Exact hostnames; explain whether subdomains represent separate units.
- Any sector, popularity, or geographic labels and their source.
- Selection seed and probabilities if sampling randomly.
- Code revision, configuration, collection dates, and source-network location.
- The outcome for every selected domain, including opt-outs and failed scans.

The existing `frame-sample` command supports reproducible stratified selection; use it if that design suits the question. The [example frame](../../examples/pilot_frame.example.csv) is illustrative, not a research population. See [analysis](../analysis.md) for commands.

Do not replace blocked or failed sites just to improve completion rates. Report missingness and restrict conclusions to the sampled population. Compare countries only with a justified geographic design, not a site's top-level domain or one scanner location.

Resolve detector validity and the [open collection issues](../review-2026-11.md#remaining-issues) before increasing volume. Use descriptive results to decide whether a larger or representative study is worthwhile.
