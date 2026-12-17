# What made two paid posts look free?

**16 December 2026 · Both paid notices now match on replay.** Neither a failed detection nor an ad proves that the page is free. The scanner records evidence of a gate, not whether payment is enforced.

| Same-publisher pair | What singled out the paid work? | Before → after |
|---|---|---|
| [Stratechery Update](https://stratechery.com/2026/amazon-earnings-the-chip-question-about-agents/) and [free Article](https://stratechery.com/2026/the-individual-exception/) | The post’s WordPress category matches a same-site category link described as subscriber-only in a named, priced plan. The free story advertises paid features without that match. | 1/2 → 2/2 |
| [Disconnect paid roundup](https://disconnect.blog/roundup-elon-musk-unmasked/) and [free roundup](https://disconnect.blog/roundup-imploding-subs-and-a-billionaire/) | The author requests a paid upgrade to read the rest of the first and explicitly makes the second free. The first has a paying-subscribers-only heading in the selected article’s membership panel. | 1/2 → 2/2 |

The [original Stratechery comparison](../validation/results-operator-evidence-followup-live.json) and [new Disconnect comparison](../validation/results-2026-12-16-release-check.json) preserve both misses. The fixes use page structure, not publisher domains, specific titles, prices or catalog lookups. The category match is a **possible** restriction. A paid plan alone, a related story’s gate, a hidden heading, or an unrelated category does not qualify.

## Earlier testing limits

The [new paywall](paywall-transfer.md) and [subscription](subscription-transfer.md) checks supersede the following decisions.

[Replay of 20 complete responses](../validation/results-2026-12-16-reader-followup.json): **17/17 paywall labels, 2/3 subscription labels**. These are known inputs, not a new accuracy estimate. The two new Disconnect pages were selected and [labeled](../validation/labels-release-check.json) before capture, then used to repair the detector. The replay made no requests. [Portable controls](../tests/test_page_signals_probe.py) exercise the boundaries; [full replay](../tests/test_publisher_replay.py) checks the original body hashes where private inputs are available.

- **Paywall: Limited.** We recognize a paid [limit notice](exhausted-meter.md), not an observed change in a reader’s allowance. Test a second publisher’s exhausted article state and a confirmed hard wall before promotion.
- **Subscription: Limited.** The [original Dailymotion label](../validation/labels-2026-11-29-work-subscription.json) predicted a literal false declaration, not free playback. The [captured page](../validation/dec5-work-observations.json) had no such property or even JSON-LD. The mismatch stands. The scanner now also recognizes an unambiguous local reference to a typed subscription plan; that form has synthetic tests only. A second current publisher with a confirmed positive work declaration is still needed.
