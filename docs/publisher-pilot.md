# What a reader actually gets

**Original pilot.** The [follow-up and current decisions](publisher-validation.md) include the repaired one-cent and BBC cases, plus fresh comparisons. The results below are the original measurements.

Three works in the [LetterHarbor library](https://letterharbor-demo.synaps.media/) all returned HTTP 200. Its separate index labels one public, one members-only and one paid. The prefixes look alike; only the public work contained the full checklist. This is one operator's working demo, not three independent publishers.

| Operator label | What we found without signing in |
| --- | --- |
| Free | The checklist was present; paid cards pointing to *other* works were not counted as a wall. |
| Free account | The welcome-email guide offered a preview with free registration for the rest. The scanner found a registration requirement, not a price. |
| Paid membership | The rate-card template stopped at a paid-subscriber notice. The old collector missed it. |
| Metered | Fingerprint's first article announced an allowance. The collector found the notice. We did not consume the allowance or test the exhausted state. |
| Single purchase | [Paperwall](https://www.paperwall.app/demo) labeled the article as costing one cent. The collector found no paid marker. No payment or inference about enforcement. |

The [six prespecified comparisons](../validation/labels-2026-11-30-publisher.json) improved from [two matches](../validation/results-2026-11-30-publisher-before.json) to [five](../validation/results-2026-11-30-publisher.json) on exactly the same saved responses. These labels come from the operators, separate from the detector. They are not blind ratings by two researchers. Neither of Smidgen’s two hard-wall demo pages was usable (both HTTP 500). Our collector deferred both PLOS URLs under its politeness policy. None counts as open or closed.

## What still prevents 10/10?

Four are Ready: **named bot purposes, explicit login responses, declared licenses and linked JSON API descriptions**. Each of the other six now has a specific evidence gap:

| Field | New evidence | Still needed |
| --- | --- | --- |
| Reader paywall | Free, members-only, paid and declared-meter examples above. | The one-cent miss; a labeled exhausted-meter response and a hard wall on another implementation. |
| Subscription declaration | A publisher explicitly declared true on a film and false on an episode. A second platform returned a generic 200 page without its externally labeled markup. [Comparison](readiness-subscription.md) | Both values on another independent implementation; an actual work with a subscription object, not just a fixture. |
| Browser vs. HTTP | The collector compares paragraph text in one identifiable article, ignoring navigation and related cards. The first live attempt abstained; the [corrected selector](../validation/results-2026-11-30-article-paragraphs-confirm.json) found unchanged paragraphs on the free checklist despite different HTML lengths. | Another real work with a labeled, **changed** article body. Same text does not prove equal visibility; pages without an identifiable article remain unknown. |
| Scraping terms | [Five of five](readiness-publisher-policy.md) clause comparisons matched. They include independently analyzed Guardian/NYT restrictions and a PLOS permission. | Current, held-out documents with mixed actors and exceptions. This detector cannot distinguish permission from silence. |
| AI-use terms | [Four of five](readiness-publisher-policy.md) comparisons matched; the BBC condition depends on a heading and was missed. | Heading-dependent clauses, exceptions and fresh independently labeled documents. An external legal interpretation is not necessarily an explicit training clause. |
| Challenge response | [AWS published](https://aws.amazon.com/blogs/networking-and-content-delivery/using-aws-waf-intelligent-threat-mitigations-with-cross-origin-api-access/) an actual CAPTCHA response. Its normal 200 control has collapsed headers. [Provider evidence](provider-coverage.md) | An ordinary control with inspectable headers; no unsupported inferences about other vendors. |

**Production footprint (November 29 Pacific):** [19 HTTP attempts across 11 publisher targets](../validation/publisher-receipts.json), [six for subscription metadata](../validation/work-subscription-receipts.json), and two bounded visits to the same free checklist (four direct HTTP attempts plus eight first-party browser requests total). No retries, login, checkout, media playback or challenge interactions. Source research, offline replays and local browser tests are separate from these counts. The [Access Atlas](access-atlas.html) shows the findings, not a web-wide prevalence estimate.
