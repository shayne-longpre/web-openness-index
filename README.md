# Web Openness Observatory

We study how websites allow, restrict, and describe access to their public content. The scanner checks a site's homepage, crawler rules, and a few linked resources, then saves the evidence. It does not crawl the whole site or bypass restrictions.

[Open the Access Atlas](docs/access-atlas.html) · [Start here](docs/START_HERE.md) · [Signal table](docs/signals.md) · [Six priority signals: latest evidence](docs/publisher-validation.md)

Download the atlas HTML and open it offline. [Compare 30 selected pages](docs/access-atlas.html#compare) from 22 hosts: what the reader receives, which crawlers the rules exclude, and which machine links the page advertises. These are test cases, not a sample of the web.

[250-site diagnostic: findings and new checks](docs/static-pilot.md) · [Eight questions](docs/access-atlas.html#first-release) organize the [20 pilot-ready checks](docs/access-atlas.html#checks). Open a check for its definition, comparisons and misses. The [full registry](docs/access-atlas.html#evidence) includes diagnostics. See the [audit and next priorities](docs/mvp-review.md) and [validation handbook](docs/web-openness-review.html). Rebuild with `python3 scripts/build_atlas.py`.

## What works today

The Python collector has code paths for 120 fields, a resumable batch runner, and CSV/JSON exports. These are **not 120 validated measures of openness**: some are diagnostics, hints, or duplicates. **76 fields have reviewed real-site comparisons; 59 are Ready within defined scopes** ([first-release audit](docs/mvp-review.md)). The [signal table](docs/signals.md) separates code availability, live checks, and maturity.

Choose sites from the [ranked site catalog](docs/site-catalog.md): 100,000 popularity ranks, source-labeled website types, and domain counts from historical and newer open training data.

[Reference catalogs](docs/reference-sources.md) now connect Cloudflare's bot directory and Tranco rankings to reproducible offline snapshots. Website categories still need human review before sampling. The [provider audit](docs/provider-coverage.md) separates documented markers, matching examples and unvalidated gaps.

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
- Resolve the [remaining provider gaps](docs/provider-coverage.md#evidence-and-next-check) before expanding claims or collection.

| Document | Purpose |
| --- | --- |
| [Start here](docs/START_HERE.md) | Goal, current limits, next tasks |
| [Signals](docs/signals.md) | All 120 fields, plain-language definitions, maturity |
| [Validation](docs/validation.md) | How a signal earns a live-checked/Ready label |
| [Architecture](docs/architecture.md) | Where code belongs |
| [Contributing](CONTRIBUTING.md) | Setup, checks, pull requests |
| [Analysis and plots](docs/plots.md) | Useful outputs without a composite score |
| [Study design](docs/study.md) | Select 1k–100k domains, shortlist pages and compare weights offline |
| [First 1,000 domains](docs/domain-review.md) | Which sites have evidence for both function and topic? |
| [Deployment](docs/deployment.md) | Identity, network controls, and operating limits |
