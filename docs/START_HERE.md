# Start here

## Goal

Some websites publish feeds and APIs; others restrict crawlers or require payment or login. We want to describe those differences and track changes over time, with evidence that others can check.

The current scanner visits a homepage and a small set of public resources. It reads crawler rules, records responses, and looks for access-related declarations and hints. It does not test every page, represent a typical human visitor, or determine a site's complete legal policy.

## What exists

- Small Python probes collect 120 fields into JSON snapshots.
- A resumable batch runner tracks jobs in SQLite.
- An exporter produces scan, observation, and change tables.
- Offline tests check known inputs; live checks expose failures on real websites.

Many fields are debugging context rather than measures of openness. All 120 have code; 76 have reviewed real-site comparisons, and 59 are Ready within defined scopes. Start with the [signal progress table](access-atlas.html#evidence), [first-release audit](mvp-review.md), [study design](study.md), and [reference catalogs](reference-sources.md). [Provider detection](provider-coverage.md) remains incomplete; do not read a product clue as proof of blocking.

For a quick example, open the [Access Atlas](access-atlas.html#progress) or read [which priority signals passed and what remains](publisher-validation.md).

## First hour

```bash
git clone https://github.com/shayne-longpre/web-openness-index.git
cd web-openness-index
uv sync --all-groups
make check
```

Read [architecture](architecture.md) to find the code, then choose one signal family. Compare its documented claim with its tests and implementation. Keep live scans small and follow the [scanner policy](scanner.md).

## Next three tasks

1. **Replay 12 sites.** Run `uv run pytest -qs tests/test_access_panel.py` offline. Compare a wildcard rule, a named exception and a missing file. Write expected answers for new cases before running the detector.
2. **Extend the validated core.** Collect operator-labeled challenge and ordinary-response pairs, or label a new page-level declaration. Follow [the validation checklist](validation.md), fix mismatches, and update the table; do not promote a field solely because unit tests pass.
3. **Read the [250-site pilot](static-pilot.md).** Include batch job outcomes in exports and review privacy before publishing. Reproduce the [same-site weighting comparison](study.md) offline. Inspect the 1,000-domain plan and missing labels before scheduling any scans.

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
