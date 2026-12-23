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

## The 1,000-domain pilot

The pilot uses the package above. Its [scripts](../scripts/) have three separate jobs:

| Job | Start here | Boundary |
| --- | --- | --- |
| Collect | [Queue](../scripts/pilot_pairs.py) → [one visit](../scripts/pilot_visit.py) → [browser](../scripts/paired_browser.py) | The queue owns claims and pacing. Both browsers share a request budget. |
| Interpret | [Question definitions](../scripts/pilot_indicators.py) → [visit matrix](../scripts/pilot_matrix.py) → [coverage](../scripts/pilot_quality.py) | One visit per site, plus independent DNS. No stitching together a complete page across dates. |
| Check and publish | [Join](../scripts/pilot_update.py) → [checkpoints](../scripts/pilot_progress.py) → [scorecard](../scripts/pilot_scorecard.py) | Validate before writing. Only aggregate results leave the private directory. |

- **Recovery:** [Size rechecks](../scripts/pilot_size_recheck.py) require a reviewed, truncated visit and fresh crawler rules. [Stop replay](../scripts/pilot_stop_replay.py) checks saved HTML for explicit interruptions. It changes only the outcome summary, never the server status or the 37 answers.
- **Confidence:** [Browser grades](../scripts/pilot_browser_evidence.py) use [paragraph comparisons](../scripts/pilot_corroboration.py), [linked-page comparisons](../scripts/pilot_prose_replay.py) and [native tool checks](../scripts/pilot_tool_replay.py). The [first-screen check](../scripts/pilot_screen.py) reports text placement separately. These run offline. Neither a repeated clue nor a [possible site move](../src/web_openness/site_identity.py) fills an unanswered question.
- **Publication:** `pilot_update.py --publish-summary` produces the Markdown scorecard and [public counts](../validation/atlas-pilot.json) through a [limited export](../scripts/pilot_public.py). [Build the Atlas](pilot.md#rebuild-the-atlas-without-private-data) from those counts and checked-in validation records. It does not read private visits.

To change a detector, start with a failing example in `tests/`. Change the parser, then the mapping to an indicator if necessary. If the meaning of a counted answer changes, start a new comparison series or rescore the entire fixed panel. Never edit a historical checkpoint to match a new definition.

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
- Browser files require permission on their own origin. The pilot's [reviewed library test](pilot.md#reviewed-library-test) adds one explicitly approved origin, not general browsing. Missing files can prevent full rendering. Archive lookups still need shared provider pacing before parallel use.

See the [follow-up review](adversarial-review-2026-11-27.md) for evidence and priorities. These limitations are not reasons to add another infrastructure layer.

## Change rules

Keep one measurement concern per module. Split code when responsibilities or tests diverge, not to meet a line-count target. Test positive, negative, malformed, and unavailable inputs. Changes to field meanings require updated documentation and a version note.

Use one coordinator and low concurrency for now. Add workers only after measuring runtime and request burden, while keeping domains disjoint and accounting for shared third-party services.
