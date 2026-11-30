# Start here

## Goal

Some websites publish feeds and APIs; others restrict crawlers or require payment or login. We want to describe those differences and track changes over time, with evidence that others can check.

The current scanner visits a homepage and a small set of public resources. It reads crawler rules, records responses, and looks for access-related declarations and hints. It does not test every page, represent a typical human visitor, or determine a site's complete legal policy.

## What exists

- Small Python probes collect 113 fields into JSON snapshots.
- A resumable batch runner tracks jobs in SQLite.
- An exporter produces scan, observation, and change tables.
- Offline tests check known inputs; live checks expose failures on real websites.

Many fields are debugging context rather than measures of openness. All 113 have code; 66 have matching real-site comparisons, and 42 are Ready within defined scopes. Start with the [progress page](web-openness-review.html), [latest test coverage](readiness-priority.md), and [reference catalogs](reference-sources.md). [Provider detection](provider-coverage.md) remains incomplete; do not read a product clue as proof of blocking.

For a quick example, open the [Access Atlas](access-atlas.html#progress) or read [why the six priority signals are still in testing](publisher-validation.md).

## First hour

```bash
git clone https://github.com/shayne-longpre/web-openness-index.git
cd web-openness-index
uv sync --all-groups
make check
```

Read [architecture](architecture.md) to find the code, then choose one signal family. Compare its documented claim with its tests and implementation. Keep live scans small and follow the [scanner policy](scanner.md).

## Next three tasks

1. **Check the labels.** Recover the URLs and scan outputs behind Abigail's review, or label new examples independently. Choose clear positive, negative, and ambiguous examples; record the expected findings before running the detector.
2. **Extend the validated core.** Collect operator-labeled challenge and ordinary-response pairs, or label a new page-level declaration. Follow [the validation checklist](validation.md), fix mismatches, and update the table; do not promote a field solely because unit tests pass.
3. **Run a small pilot.** Include batch job outcomes in exports and review privacy before publishing. Scan a reviewed domain list, inspect missing results, then make the [first plots](plots.md). Increase sample size only when the results justify it.

Use the existing atlas; these tasks do not need a distributed queue or a composite score.

## Reading a result

| Outcome | Meaning |
| --- | --- |
| `observed` | A result was obtained; its value may be `false`. |
| `no_evidence` | This method found no supporting evidence. |
| `skipped` | Collection was deliberately prevented or disabled. |
| `error` | Collection or parsing failed. |
| `not_recorded` | The export/report found no entry for this signal in the snapshot. |

The last four do not mean `false`. `not_recorded` is an export/report state, not a new snapshot outcome. Confidence numbers are hand-assigned labels, not measured probabilities of correctness.
