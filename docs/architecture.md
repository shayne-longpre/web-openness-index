# Architecture

One Python package, JSON files, and SQLite are enough for the current work.

```text
reviewed domains → runner → scanner/probes → JSON snapshots → CSV tables → plots
```

| Module | Responsibility |
| --- | --- |
| `config.py` | Identity and request, byte, and time limits |
| `safety.py`, `domains.py` | Destination checks and hostname handling |
| `client.py`, `politeness.py` | HTTP attempts, limits, pacing, retries |
| `probes/` | Parse or collect one measurement family |
| `pipeline.py` | Run probes and assemble a snapshot |
| `browser_policy.py`, `playwright_worker.py` | Optional bounded browser rendering |
| `archive.py` | Optional archive lookup |
| `models.py`, `schema.py`, `signals.py` | Result format, compatibility, field registry |
| `storage.py`, `runner.py` | Immutable files and resumable batch jobs |
| `frame.py`, `analysis.py` | Sample selection and table exports |
| `catalogs.py`, `bots.py` | Explicit reference-data refreshes and offline bot-name annotations |
| `cli.py` | Command-line wiring |

Paths above are relative to [`src/web_openness/`](../src/web_openness/).

## Probe contract

A probe receives shared context and returns named observations. Reuse fetched responses; do not make another request just to parse a different feature. Use the shared client for origin HTTP requests, and keep parsing functions testable without a network.

An observation records a value, outcome, method, confidence label, and minimal evidence. A snapshot records observations, request attempts, timing, versions, and probe errors. Keep snapshots immutable; regenerate analysis tables when interpretation changes.

The pipeline runs DNS/TLS, robots, sitemap, homepage, response/HTML parsers, policy pages, optional browser, `llms.txt`, and preservation probes. The origin HTTP budget is shared; browser and archive work have separate limits. DNS/TLS are not HTTP requests.

Reference refreshes are separate commands, not scanner probes. `scripts/refresh_catalogs.py` downloads dated bot/Tranco/category snapshots; `bots.py` only reads packaged data during scans. `probes/provider_signals.py` extracts passive clues from existing robots/page responses without fetching anything. See [sources and refreshes](reference-sources.md).

## Known boundaries

- Targets default to the origin; `--page` explicitly retains the supplied path/query. Snapshots record the selected `target_url`.
- Probe errors and HTTP budget exhaustion are isolated; later cached parsers still run. Registered fields of a failing probe receive explicit errors. Old snapshots may still contain missing keys.
- A domain can fail before a snapshot exists. Export with `--state` and `--run-id` to include those jobs in coverage totals.
- Direct HTTP checks robots permission and the cease list at every attempt, including redirects. Unknown-origin permission is refused rather than inferred from another site's rules; robots retrieval itself is the bootstrap exception.
- Browser requests require known same-origin policy; blocked assets or limits can prevent full loading. Archive lookups still need shared provider pacing before parallel use.

See the [follow-up review](adversarial-review-2026-11-27.md) for evidence and priorities. These limitations are not reasons to add another infrastructure layer.

## Change rules

Keep one measurement concern per module. Split code when responsibilities or tests diverge, not to meet a line-count target. Test positive, negative, malformed, and unavailable inputs. Changes to field meanings require updated documentation and a version note.

Use one coordinator and low concurrency for now. Add workers only after measuring runtime and request burden, while keeping domains disjoint and accounting for shared third-party services.
