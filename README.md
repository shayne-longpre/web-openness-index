# Web Openness Observatory

What can a person read, what may a crawler fetch, and what can an assistant discover? We compare what a site **declares** with what our client **receives**. A published restriction, a blocked request and a paywall are different findings.

**[Start with the Access Atlas](docs/access-atlas.html)** · [Collaborator guide](docs/START_HERE.md) · [Scorecard](validation/chrome-update.md) · [Methods](docs/pilot.md)

On GitHub, choose **Download raw file** and open the HTML in a browser. The Atlas works offline. To rebuild it from a checkout, run `python3 scripts/build_atlas.py` from the repository root. No downloads, private crawl files or server required.

## What the pilot measures

The [37 questions](validation/chrome-update.md#coverage-by-question) cover reader access, crawler rules, reuse, assistant interfaces and delivery. The [sample](docs/crux-sample.md) is fixed. The scorecard shows unanswered questions alongside findings, including the sites that returned no page. It measures collection coverage, not how open the whole web is.

- **Useful now:** compare published crawler rules and technical clues on the pages we received. [Site profiles](validation/chrome-coverage.md) describe the sample separately.
- **Still experimental:** whether a visitor could read an entire article or use a tool. Most browser views lack files. A detected service does not prove it blocked anyone.

In the Atlas, choose **Every site** to see which questions have answers across the selected group. Switch from usable pages to all 1,000 domains to see what is missing. The [field registry](docs/signals.md) includes diagnostics; its 120 entries are not 120 independent measures.

## Start offline

To work on the crawler, Python 3.12+ and [uv](https://docs.astral.sh/uv/) are required. After setup, these tests use local examples and need no credentials.

```sh
uv sync --all-groups
uv run pytest -qs tests/test_access_panel.py
uv run pytest -q tests/test_pilot_browser_evidence.py tests/test_pilot_progress.py
```

For development, see [architecture](docs/architecture.md), [test and review requirements](CONTRIBUTING.md) and [validation](docs/validation.md). Run `make check` before submitting a change.

## Further reading

- [Study design and weighting](docs/study.md) · [Ranked domains](docs/site-catalog.md) · [Bot and site reference sources](docs/reference-sources.md)
- [Article and policy validation](docs/publisher-validation.md) · [Provider evidence](docs/provider-coverage.md) · [Original benchmark](docs/mvp-review.md)
- [Scanner policy](docs/scanner.md) · [Small live checks](docs/smoke_test.md) · [Batch operations and exports](docs/operations.md) · [Deployment](docs/deployment.md)

Live collection requires a reviewed scope and an identified, rate-limited client. We do not log in, submit forms, call discovered tools or bypass refusals.
