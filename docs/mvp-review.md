# What can we say about access?

**16 December 2026 · 20 of 20 first-release measures are Ready for a pilot.** A page can be readable, ask AI trainers to stay away and advertise a tool to agents, all at once. Report these separately. Do not average them into a ranking.

[Compare pages](access-atlas.html) · [Eight questions](access-atlas.html#first-release) · [Twenty checks](access-atlas.html#checks) · [How a field earns Ready](validation.md)

## The most useful comparison

Keep the URL, visit and unit of evidence together. We [replayed 30 pages from 22 hosts](../validation/page-pairs.json), each with the rules file from that visit. No new requests. Four non-200 pages are test controls, not publisher refusals. This is a test set, not a survey.

- **The GTM Directory** excluded both training names on its AI policy page but linked to an MCP resource. Finding a link does not tell us whether a tool works.
- **New Scientist** excluded the same eight names on two articles. Only one declared that it was not free. Neither used the separate subscription flag.
- **Kasada** excluded none of the ten names at its homepage while asking that content not be used for training. Fetching and reuse are different decisions.

The [replay](../scripts/replay_page_pairs.py) requires a unique matching URL and verifies the retained bodies. We count same-site machine links, including API documentation, separately from feeds. MCP and agent-card counts include examples on other sites. No page content, cookies or payment credentials are published. [Tests](../tests/test_page_pairs.py) cross-check the 14 pages in the separate link trial and replay original responses when present.

## What changed after this review?

The [250-site diagnostic](static-pilot.md) tested homepage–work pairs, article text, machine-readable reuse terms and agent discovery. [Four supporting checks](readiness-technical.md) now have scoped evidence from saved responses. Keep the original 20 fixed for comparisons. [Choose a sample and weights](study.md) before the next wave.

## What is missing?

The 20 checks are enough for a first descriptive pilot. Group them into eight questions; keep delivery and cookie names as context. Before adding another provider or scoring a site, close these gaps:

1. **Which part of the site?** Pair each homepage with a work chosen before collection. At Calendar, MDN and Simon Willison’s site, [saved rules](../validation/access-panel.json) excluded no panel names at the root but nine or ten at another path. Compare paths without visiting excluded pages. Report missing works and refusals.
2. **What could a reader finish?** Compare logged-out article text with publisher-labeled full and preview versions. Include languages beyond English, consent prompts, scripts and meters. Record “unknown” when a notice alone cannot settle it. Do not spend a quota.
3. **What use, at what price?** Keep declarations apart from enforcement. [Consent in Crisis](https://arxiv.org/abs/2407.14933) documents disagreement between access policies. We now retain three response headers in the existing diagnostics: [Content-Usage](https://www.ietf.org/archive/id/draft-ietf-aipref-attach-05.html) (draft), [TDM-Reservation](https://www.w3.org/community/reports/tdmrep/CG-FINAL-tdmrep-20240510/) and [Crawler-Price](https://developers.cloudflare.com/changelog/product/ai-crawl-control/). These are bounded strings, tested locally, not legal judgments or validated prices. Older captures did not record them. Next check response, page and site-wide scopes against one another.
4. **Can software actually use it?** Distinguish a link, a valid public description, sign-in, payment and a successful read. [Browser tools](https://developer.chrome.com/docs/modern-web-guidance/guides/webmcp/webmcp) can also appear in a user's session without an API link. Test only on controlled sites with read-only tasks. [A controlled assistant study](https://arxiv.org/abs/2607.14447) illustrates why server logs, rather than visible answers, are needed to establish visits.

For a trend, repeat a preselected sample by rank and sector. Freeze the ten names, parser version, path and collection conditions, and reprocess both dates with the same rules. Show attrition and unknowns alongside changes. Do not count a newly supported header as a change by a publisher.

## What to report

| Who or what? | Ready for this question | Still exploratory |
| --- | --- | --- |
| Readers · 6/6 | Final response status, rate limiting, explicit sign-in evidence, paywall clues, subscription declarations and challenge markers | Whether a given person could finish the article, or had free views left |
| Crawlers · 7/7 | Named and default path rules, purposes of known names, exclusions by purpose, content-use preferences, page directives, changes to comparable browser paragraphs and bot-control cookie names | What happens to a real named bot |
| Agents · 6/6 | Advertised feeds, recognized OpenAPI descriptions, candidate tool links, MCP resources, agent cards and TollBit DNS clues | Whether a tool works or an agent must pay |
| Delivery · 1/1 | Four families of delivery-network markers on recorded responses | A network’s presence does not prove a block |

The full registry has 120 fields, including two duplicates. **59 of 118 are Ready** for their documented claims. The older [ten difficult measures](publisher-validation.md) are a separate set, now 8/10. Do not add these counts.

## What changed

- **Crawler rules.** The scanner now separates ten named fetchers by purpose at the requested path. In [12 cases](../validation/access-panel.json), Reddit’s wildcard excluded all ten, Daring Fireball excluded one AI search name, and Akamai’s unreadable file left all ten unknown. Names describe the test, not authenticated traffic. A search index can also feed AI answers.
- **Preferences and previews.** Kasada allowed fetching at the root while declining AI training. Climate & Capital Media stated a reuse preference alongside its crawler rules. [Nine saved pages](../validation/crawler-followup.json) covered six with recognized instructions, two without, and one too large to judge. The earlier Kasada label omitted a separate Googlebot rule; we kept the [disagreement](../validation/results-2026-12-16-access-panel.json). Real positives here are HTML; repeated HTTP header cases use a [local server](../tests/test_http_local.py). We report literal instructions, not enforcement. See [Google’s directive guide](https://developers.google.com/search/docs/crawling-indexing/robots-meta-tag) and [Cloudflare’s preference syntax](https://developers.cloudflare.com/bots/additional-configurations/managed-robots-txt/).
- **Agent links.** [42 destination lists across 14 sites](machine-followup.md) matched on replay. Socionet linked to three of its own MCP resources and one third-party example. We separate those links and never invoke tools.
- **Delivery.** [16 response-header comparisons](provider-followup.md) now match, including two Fastly misses. Four provider families are covered. A clue about delivery is not a challenge or a block.

## Five new checks

| What can we report? | What tested the distinction? |
| --- | --- |
| [Paywall clues](paywall-transfer.md) | Billionaires.Africa put a paid notice before the story. Habitat sent two possible meter states; we report the purchase prompt, not the reader’s balance. Tangle and Habitat required repairs. |
| [Subscription declarations](subscription-transfer.md) | A video at Evolve University contained a line break in its description. After repair, a different lesson returned an explicit yes on the first visit. New Scientist labeled an article subscriber-only but omitted this separate declaration. |
| [Challenge responses](challenge-controls.md) | A successful HTTP status can still carry a challenge. We skip the interstitial. Published AWS and Cloudflare examples supplement our saved visits; the ordinary AWS control is partial. |
| [Bot-control cookies](provider-followup.md#cookie-names-not-cookie-policies) | Four published responses from three sites supplied Akamai names missing from our capture set. Three new rules-file responses did not. Cookies do not explain a denial. |
| [TollBit DNS](provider-followup.md#a-domain-check-is-not-a-purchase) | Ten direct DNS comparisons matched. Two delegations named TollBit and three had a supporting verification record. Three directory examples showed no gateway evidence. |

The [new HTTP check](../validation/targets-access-holdout.json) made 29 anonymous GETs on nine hosts: 16 rules files and 13 permitted pages. One page exceeded the byte cap. No redirects, retries, browser assets, credentials or playback. DNS and published records were checked separately. Cases were chosen to expose differences, not to estimate prevalence.

Do not use automated terms-of-service verdicts. The [policy trial](policy-release.md) found only 8/17 scraping restrictions and 5/13 training restrictions where both readers agreed.

## How to repeat the checks

The [six-site check](../validation/targets-release-check.json) used 14 requests, including a free/paid pair. Of [13 initial comparisons](../validation/results-2026-12-16-release-check.json), 11 matched, Disconnect’s paid page was missed and Vike’s HTML exceeded the cap. Both outcomes remain recorded. The separate retail check used two requests. Replays are regression checks, not blind accuracy estimates.

The [popularity pilot](../validation/ranked-rules-pilot.json) reused every retained rules response matching Tranco PY4VJ’s top 100,000 up to the cutoff, taking the earliest record per rank. We ignored one leading `www.` for joining only, then evaluated `/` on the actual host. **24 of 29** were interpretable. All five unavailable cases were in ranks 1,001–10,000. This selected sample tests missing-data handling, not prevalence. Before a larger study, draw a new sample from a [reviewed frame](methodology/pilot_sampling.md) and retain nonresponses.

After [setup](START_HERE.md), run offline:

```sh
uv run pytest -qs tests/test_access_panel.py tests/test_release_controls.py tests/test_machine_followup.py tests/test_provider_followup.py tests/test_publisher_replay.py
uv run pytest -q tests/test_paywall_transfer.py tests/test_subscription_transfer.py tests/test_subscription_course_pair.py tests/test_dns_metadata_probe.py tests/test_challenge_controls.py
```

Public excerpts, recorded results and synthetic controls work in a fresh checkout. Private full responses are checked when available. The [ranked replay](../scripts/replay_ranked_rules.py) needs the local Tranco file and saved captures. To recheck one public rules file, use a new output directory:

```sh
uv run python scripts/capture_validation.py --robots-only --no-redirects --targets validation/targets-access-panel.json --case daring-search --output data/validation/daring-check
```
