# What can we say about access?

**16 December 2026 · 15 of 20 first-release measures are Ready.** A page can be readable, ask AI trainers to stay away and advertise a tool to agents, all at once. Report these separately. Do not average them into a ranking.

[First release](access-atlas.html#first-release) · [Five open questions](access-atlas.html#remaining) · [Full table](signals.md) · [How a field earns Ready](validation.md)

## What to report

| Who or what? | Ready for this question | Still exploratory |
| --- | --- | --- |
| Readers · 3/6 | Final response status, rate limiting, explicit sign-in evidence | Paywalls, subscription declarations, challenge responses |
| Crawlers · 6/7 | Named and default path rules, purposes of known names, exclusions by purpose, content-use preferences, page directives, changes to comparable browser paragraphs | Bot-management clues |
| Agents · 5/6 | Advertised feeds, recognized OpenAPI JSON descriptions, candidate tool links, MCP resources and agent cards | TollBit gateway clues |
| Delivery · 1/1 | Four families of delivery-network markers on recorded responses | A network’s presence does not prove a block |

The full registry has 116 fields, including two duplicates. **50 of 114 are Ready** for their documented claims. The older [ten difficult measures](publisher-validation.md) are a separate set, still 5/10. Do not add these counts.

## What changed

- **Crawler rules.** The scanner now separates ten named fetchers by purpose at the requested path. In [12 cases](../validation/access-panel.json), Reddit’s wildcard excluded all ten, Daring Fireball excluded one AI search name, and Akamai’s unreadable file left all ten unknown. Names describe the test, not authenticated traffic. A search index can also feed AI answers.
- **Preferences and previews.** Kasada allowed fetching at the root while declining AI training. Climate & Capital Media stated a reuse preference alongside its crawler rules. [Nine saved pages](../validation/crawler-followup.json) covered six with recognized instructions, two without, and one too large to judge. The earlier Kasada label omitted a separate Googlebot rule; we kept the [disagreement](../validation/results-2026-12-16-access-panel.json). Real positives here are HTML; repeated HTTP header cases use a [local server](../tests/test_http_local.py). We report literal instructions, not enforcement. See [Google’s directive guide](https://developers.google.com/search/docs/crawling-indexing/robots-meta-tag) and [Cloudflare’s preference syntax](https://developers.cloudflare.com/bots/additional-configurations/managed-robots-txt/).
- **Agent links.** [42 destination lists across 14 sites](machine-followup.md) matched on replay. Socionet linked to three of its own MCP resources and one third-party example. We separate those links and never invoke tools.
- **Delivery.** [16 response-header comparisons](provider-followup.md) now match, including two Fastly misses. Four provider families are covered. A clue about delivery is not a challenge or a block.

## Five open questions

| What is missing? | What would change the decision? |
| --- | --- |
| Paywall | [17/17 known cases](reader-followup.md) now match, including Stratechery and Disconnect. Check a fresh hard wall and an independently confirmed exhausted article allowance at a second publisher, with open controls. |
| Subscription | Only 2/3 declarations matched. Dailymotion’s saved page lacked the expected field. Find a complete positive from a second publisher and resolve that discrepancy. A site’s [price list](../validation/publisher-offers.json) does not label every work. |
| Challenge | Obtain comparable ordinary and challenged client responses from an AWS operator, plus a second labeled Cloudflare challenge. Never trigger or solve a challenge for the study. |
| Bot controls | The [retailer’s disclosure](https://www.ikea.com/it/it/files/pdf/05/77/05772b91/new-cookie-scan-10022025.pdf) lists Akamai, but our [two responses](../validation/results-2026-12-16-cookie-notice.json) showed a Cloudflare clue. We need actual Akamai evidence in a recorded response, not a policy listing. |
| TollBit | Two [conventional hostnames](../validation/tollbit-dns-2026-11-29.json) used generic DNS. Confirm a provider-named alias or delegation on a real publisher before attributing it. A fee would need separate evidence. |

Do not use automated terms-of-service verdicts. The [policy trial](policy-release.md) found only 8/17 scraping restrictions and 5/13 training restrictions where both readers agreed.

## How to repeat the checks

The [six-site check](../validation/targets-release-check.json) used 14 requests, including a free/paid pair. Of [13 initial comparisons](../validation/results-2026-12-16-release-check.json), 11 matched, Disconnect’s paid page was missed and Vike’s HTML exceeded the cap. Both outcomes remain recorded. The separate retail check used two requests. Replays are regression checks, not blind accuracy estimates.

The [popularity pilot](../validation/ranked-rules-pilot.json) reused every retained rules response matching Tranco PY4VJ’s top 100,000 up to the cutoff, taking the earliest record per rank. We ignored one leading `www.` for joining only, then evaluated `/` on the actual host. **24 of 29** were interpretable. All five unavailable cases were in ranks 1,001–10,000. This selected sample tests missing-data handling, not prevalence. Before a larger study, draw a new sample from a [reviewed frame](methodology/pilot_sampling.md) and retain nonresponses.

After [setup](START_HERE.md), run offline:

```sh
uv run pytest -qs tests/test_access_panel.py tests/test_release_controls.py tests/test_machine_followup.py tests/test_provider_followup.py tests/test_publisher_replay.py
```

Public excerpts, recorded results and synthetic controls work in a fresh checkout. Private full responses are checked when available. The [ranked replay](../scripts/replay_ranked_rules.py) needs the local Tranco file and saved captures. To recheck one public rules file, use a new output directory:

```sh
uv run python scripts/capture_validation.py --robots-only --no-redirects --targets validation/targets-access-panel.json --case daring-search --output data/validation/daring-check
```
