# Web Openness Observatory

We study how websites allow, restrict, and describe access to their public content. The scanner checks a site's homepage, crawler rules, and a few linked resources, then saves the evidence. It does not crawl the whole site or bypass restrictions.

[Start here](docs/START_HERE.md) · [Signal table](docs/signals.md) · [Ready signals and test coverage](docs/readiness-core.md)

## What works today

The Python collector has code paths for 113 fields, a resumable batch runner, and CSV/JSON exports. These are **not 113 validated measures of openness**: some are diagnostics, hints, or duplicates. Thirty-five fields have matching live comparisons; four are [Ready for defined extraction scopes](docs/readiness-core.md). The [signal table](docs/signals.md) separates code availability, live checks, and maturity.

We do not publish an openness score. The next task is to extend the small labeled validation set, fix mismatches, and report remaining uncertainty.

## Run locally

Requires Python 3.12+ and [uv](https://docs.astral.sh/uv/).

```bash
uv sync --all-groups
make check
```

Tests are offline. For a small live check, first read the [scanner policy](docs/scanner.md):

```bash
# Replace this placeholder with a domain reviewed for collection.
uv run web-openness scan https://your-domain.example --json
```

Results go to `data/snapshots/<date>/<domain>/`. Export them with:

```bash
uv run web-openness analyze data/snapshots --output data/analysis
```

Browser rendering, archive lookup, and cache revalidation are optional. See [live checks](docs/smoke_test.md) and [batch operations](docs/operations.md).

## Working on the project

- Keep collectors small and test parsers with offline fixtures.
- Preserve uncertainty: an absent result is not a negative finding.
- Call a vendor match a hint, a linked API a candidate, and a consent banner a banner—not proof of a wall.
- Use identified, rate-limited requests; do not log in, solve challenges, or evade blocks.
- Resolve the [remaining validation gaps](docs/readiness-core.md#next) before expanding claims or collection.

| Document | Purpose |
| --- | --- |
| [Start here](docs/START_HERE.md) | Goal, current limits, next tasks |
| [Signals](docs/signals.md) | All 113 fields, plain-language definitions, maturity |
| [Validation](docs/validation.md) | How a signal earns a live-checked/Ready label |
| [Architecture](docs/architecture.md) | Where code belongs |
| [Contributing](CONTRIBUTING.md) | Setup, checks, pull requests |
| [Analysis and plots](docs/plots.md) | Useful outputs without a composite score |
| [Sampling](docs/methodology/pilot_sampling.md) | Choosing domains and stating limitations |
| [Deployment](docs/deployment.md) | Identity, network controls, and operating limits |
