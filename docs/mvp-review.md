# What can we say about access?

**16 December 2026 · Recommendation: share a measurement pilot, not a ranking.** Ask three questions about the same URL: What did a logged-out request receive? Which uses does the site ask software to avoid? Which machine interfaces can software find?

For example, [Kasada’s saved rules](../validation/access-panel.json) allow the ten names we checked at the homepage but say no to AI training. Those answers are compatible. Neither tells us what a verified crawler actually received.

## The first 20 fields

Use the [progress table](access-atlas.html#evidence) to filter by audience, importance or status. **Eight Ready** fields support the narrow statements below. **Ten Limited** fields have scope or evidence gaps. **Two MVP** fields are new and need more examples. Keep the last twelve visible as exploratory results, separate from the eight.

| Question | Ready to report | Show with limits |
| --- | --- | --- |
| Can a person get in? | Final HTTP response category; a rate-limit response on the page request; explicit sign-in evidence | Paywall clues; a subscription declaration on this work; an explicit challenge on a recorded response |
| Which crawlers are invited? | Named and default rules at a path; known purposes of declared names; comparable paragraph changes after browser rendering | Ten-name comparison by purpose (MVP); stated content-use preferences; indexing and preview rules (MVP); bot-management clues |
| Can an agent find another route? | A recognized OpenAPI JSON description; advertised feed links | Possible MCP links; agent cards; other advertised interfaces; TollBit gateway clues |
| Who delivered the response? | — | Delivery network clues. A provider name alone says nothing about blocking. |

The registry has **116 fields**. Two duplicate earlier outputs, leaving **43 Ready out of 114**. Many are diagnostics. The earlier [ten difficult measures](publisher-validation.md) are a different set, still **5/10**. Do not add these counts together.

## What changed and how we checked it

1. **Wrong crawler, wrong page.** Partial names could inherit another crawler’s rules. An index-file allowance could extend to its directory. We now match product names, preserve groups across extra directives, and compare the requested path. The fixed panel covers web search (2 names), AI training (2), AI search (3) and user-requested retrieval (3). It is not a census. The older 67-name root comparison includes controls that do not fetch pages. [Tests](../tests/test_robots.py) · [Name sources](reference-sources.md).
2. **Weak evidence looked stronger than it was.** We separated hidden prompts from visible notices and linked article declarations to the right work. [18 saved pages](../validation/results-2026-12-16-human-replay.json): 14/15 paywall and 2/3 subscription comparisons matched. The Daily Record now matches. Stratechery’s paid update and Dailymotion’s teaser still do not. These were known examples, not a fresh accuracy test.
3. **Missed or misleading interfaces.** The scanner reads published HTTP links as well as HTML. A topic tag or query mentioning MCP is not a server. A link is not a working service. [Machine tests](../tests/test_machine_discovery.py) include FlowData, The GTM Directory, Simon Willison, an agent card, and Kasada and Cloudflare headers. [Ten provider examples](../tests/test_provider_signals.py) pass 30 marker comparisons, not 30 confirmations of protection.
4. **Incorrect records or repeat visits.** Duplicate capture IDs, invalid label paths, mixed page/origin resumes and duplicate analysis runs could corrupt comparisons. Those paths now reject bad inputs or avoid double counting. Retries discard cookies, sibling smoke targets wait their turn, and an excessive retry delay defers work. [Validation](../tests/test_validation.py) · [Runner](../tests/test_runner.py) · [Client](../tests/test_client_safety.py).

**Fresh check:** eight requests to six hosts, including just two HTML pages. [14 of 15 saved expectations matched](../validation/results-2026-12-16-access-panel.json). Kasada’s HTML included an extra Google-specific preview rule missed in the [original label](../validation/labels-2026-12-16-access-panel.json). We confirmed it in the capture and kept the disagreement. The sites were selected using prior observations, not sampled at random.

## Try it without contacting websites

From the repository root after [setup](START_HERE.md):

```sh
uv run pytest -qs tests/test_access_panel.py tests/test_provider_signals.py tests/test_machine_discovery.py tests/test_publisher_replay.py
```

The [12-site comparison](../validation/access-panel.json) replays short real rules through the scanner. Look for Daring Fireball (one AI search name excluded), Reddit (all ten excluded), and Akamai (unreadable file, not ten denials). Full private captures are checked when present. Without them, the tests use public excerpts, controls and saved results; private-only tests skip. A replay does not say what is live today.

Optional: to recheck **one** public rules file, use a new output directory. This does not fetch the page or follow redirects.

```sh
uv run python scripts/capture_validation.py --robots-only --no-redirects --targets validation/targets-access-panel.json --case daring-search --output data/validation/daring-check
```

## What to check next, in order

1. **Readers:** pair a homepage with a specific article. Find publisher-labeled free, login-only, paid and exhausted-meter responses, including a free article on a paid site. A plan page alone cannot classify the article.
2. **Crawlers:** freeze a fresh panel with named exceptions, different paths, conflicting [content preferences](https://developers.cloudflare.com/bots/additional-configurations/managed-robots-txt/) and repeated [page directives](https://developers.google.com/search/docs/crawling-indexing/robots-meta-tag). Keep “not stated,” “could not read” and “excluded” distinct.
3. **Agents and hybrid access:** distinguish an [API catalog](https://www.rfc-editor.org/rfc/rfc9727.html), [agent card](https://a2a-protocol.org/latest/specification/agent-card/), remote MCP link and [in-browser tool](https://developer.chrome.com/docs/modern-web-guidance/guides/webmcp/webmcp). Next, validate public descriptions separately from sign-in, price and tool execution. Do not invoke tools or simulate verified identities.
4. **Enforcement and payment:** get labeled ordinary and challenged responses for AWS CAPTCHA and Kasada; pair a published bot price with a corresponding payment-required response. Keep delivery clues separate from the action taken. [Provider gaps](provider-coverage.md).
5. **Written terms:** leave automated legal conclusions out. On agreed examples, the [policy trial](policy-release.md) found only 8/17 scraping and 5/13 training restrictions. Link to the clause for review.

For the next pilot, freeze the site list, URL pairs, dates, panel version and expected labels first. Publish the number attempted, comparable, unavailable and excluded for every breakdown. Count sites separately from URLs. Do not average these fields into one openness score.
