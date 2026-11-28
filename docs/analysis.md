# Pilot analysis workflow

The first analysis layer deliberately uses validated CSV and JSON rather than a database service.
It is enough to audit missingness, compare repeated scans, and load the results into DuckDB, R, or
Python without coupling collection to an analysis stack.

## Reproducible sample

Prepare a UTF-8 CSV with the exact columns in
[`examples/pilot_frame.example.csv`](../examples/pilot_frame.example.csv), then freeze a seeded
selection:

```bash
uv run web-openness frame-sample data/frame/pilot-v0.1.csv \
  --frame-version pilot-v0.1 \
  --code-revision COMMIT_SHA \
  --seed pilot-v0.1-2026-08 \
  --per-stratum 4 \
  --manifest-output data/research/pilot-v0.1.manifest.json \
  --targets-output data/research/pilot-v0.1.domains.txt
```

Selection orders each eligible registrable domain by a SHA-256 key derived from the published seed.
It therefore does not depend on Python's random-number implementation or input row order. Duplicate
source memberships are merged only when their classification and eligibility fields agree. The
manifest records the input checksum, source memberships, stratum sizes, selection order, and
inclusion probabilities.

The checked-in frame is illustrative and is not a research sample.

## Snapshot exports

Export a directory containing only schema-valid domain snapshots:

```bash
uv run web-openness analyze data/snapshots --output data/analysis
```

This writes:

- `runs.csv`: one row per scan with request, outcome, and error counts;
- `observations.csv`: one row per registered or present signal per snapshot, retaining outcome separately from value;
- `changes.csv`: the latest two scans per domain and selected page, including signals that appeared or disappeared;
- `summary.json`: aggregate outcome, signal, and longitudinal counts.

The exporter validates schema `0.3.0` and migrates retained `0.1.0`/`0.2.0` snapshots, including
explicit outcomes and the original homepage target. Other malformed or mixed JSON fails the export rather than
being silently dropped. The exporter does not calculate index weights or turn missing values into
negative findings.

Absent registered keys are exported as `not_recorded`, not silently omitted or called `skipped`.
This is an export state, not a snapshot outcome. A signal newly added to the current
registry will therefore be `not_recorded` in older snapshots. Interpret changes alongside collector
versions; a changed field is not automatically a change in the website.

Without a job database, the summary explicitly says `stored_snapshots_only`. To include the full
batch population, including early failures, ceased targets, and unfinished jobs:

```bash
uv run web-openness analyze data/snapshots --state data/runner.sqlite3 \
  --run-id RUN_ID --output data/analysis
```

This adds `jobs.csv` and one `not_recorded` observation per field for every job without a snapshot.
Those rows have a job ID and no snapshot run ID. Failed attempts with unknown traffic counts retain
an unknown request count, not a fabricated zero. The selected batch controls the export population.

Exports sanitize URL credentials, query strings, and fragments by default; `--private` retains them.
Raw snapshots are unchanged. Sanitization can hide query-only changes and does not anonymize titles,
policy excerpts, or sensitive URL paths. Review a public release; do not publish raw snapshots.

DuckDB can query the exports without an import process:

```sql
SELECT signal, outcome, count(*) AS n
FROM read_csv_auto('data/analysis/observations.csv', header = true)
GROUP BY signal, outcome
ORDER BY signal, outcome;
```

Convert a table to Parquet only when dataset size or downstream tooling warrants it:

```sql
COPY (
  SELECT * FROM read_csv_auto('data/analysis/observations.csv', header = true)
) TO 'data/analysis/observations.parquet' (FORMAT PARQUET);
```

Keep raw snapshots immutable. Regenerate derived exports when analysis code changes, and record the
collector revision, frame manifest, analysis revision, and exact command in each release manifest.
Use the [plot roadmap](plots.md) to produce data-quality figures before substantive comparisons or
scores.
