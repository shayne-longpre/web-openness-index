# Can the scanner distinguish an exhausted article meter from a subscription ad?

**It detected one publisher’s explicit limit notice with a paid offer. It did not establish that a reader had used up an allowance.** On November 30, 2026 (Pacific time), The Northern Miner served its publicly indexed [Free Article Limit Reached page](https://www.northernminer.com/subscribe-login/?id=1000481692) directly, with no login. The original collector missed it; the repaired collector recognized the notice in the same saved response. The publisher's [contact directory](https://www.northernminer.com/contact/) mentioned subscriptions without presenting a gate and remained negative.

| Comparison | Expected | Original → repaired |
| --- | --- | --- |
| Northern Miner limit landing | Directly addresses the reader's exhausted weekly allowance; offers a membership and discloses a future card charge | No evidence → exhausted-meter paid offer |
| Northern Miner contact | Subscription support and links, no article-limit notice | No evidence → no evidence |

The URLs and contrast were [selected before capture](../validation/targets-exhausted-meter.json). These are [one of two matches before repair](../validation/results-2026-11-30-exhausted-meter-before.json) and [two of two afterward](../validation/results-2026-11-30-exhausted-meter.json) on the same complete HTML responses, **not two independent validations of the fix**. In a [separate current live control](../validation/results-2026-11-30-meter-faq.json), [The Bookseller's help page](https://www.thebookseller.com/faqs/faqs---frequently-asked-questions) quotes an article-limit message. It did not itself present a paid notice to the collector. The site distinguishes a free guest-registration stage from paid access; reaching an article limit need not mean payment.

## What the new marker means

`text:exhausted-meter-paid-offer` on `human.paywall_detected` records **three things in the same small, closed panel**: direct wording that the allowance is exhausted; a subscription or membership action; and either a positive term price or an affirmative card-charge disclosure giving an amount or timing. A zero-dollar authorization, a negated or hypothetical charge, or a link to subscribe alone does not qualify. Recognized free-registration language suppresses a match in **that panel**, not in unrelated panels. A conflicting reader-directed remaining-count notice can also make the HTML ambiguous. Quotes, examples inside code, hidden/inert markup, clipped panels, and offers in a different section are not joined. The marker does not assert visual visibility, enforceability, or that payment is the only route.

The [source register](../validation/exhausted-meter-artifacts.json) and [offline tests](../tests/test_exhausted_meter.py) preserve additional distinctions:

- In a [2024 presentation, slide 6](https://www.inma.org/modules/event/2024SubscriberAcquisition/replay/DaryaUshakov_INMAMC24SUB.pdf#page=6), the Philadelphia Inquirer's SVP of consumer marketing shows a limit-reached creative beside its introductory price and membership action. Those short strings in a reconstructed panel produced the paid-exhaustion marker.
- In a [Fairfax presentation, slide 22](https://eventsarchive.wan-ifra.org/sites/default/files/field_ecm_file/jess_ross_paid_content_i_laying_the_foundation_for_the_middle_east.pdf#page=22), the pictured Sydney Morning Herald reader has **three articles left** beside a subscribe button. Replaying those two labels produced no paid-exhaustion marker.
- A transcription of The Bookseller FAQ was also negative. This overlaps the live FAQ; do not count it as another site.

The screenshots were visually reviewed, and the register gives hashes and slide numbers. **Only the wording was replayed**, in new HTML wrappers. No slides were sent through a native PDF or visual scanner; none is a current reader-session capture.

## Traffic, reproduction and readiness

The [Northern Miner receipt](../validation/exhausted-meter-receipts.json) contains four direct GETs: robots plus landing page, then robots plus contact. All returned 200 without truncation. The separate Bookseller check used two more direct GETs. No browser, redirects, retries, accounts, form submissions, article requests or purchases; no allowance was spent. Reading public source materials is separate from these targeted scanner requests.

With the two original, privately retained hash-checked inputs, the normal [replay tool](../scripts/replay_validation.py) reproduces the marker through the production probes, without visiting either publisher. Portable tests need no private files:

```sh
uv run pytest -q tests/test_exhausted_meter.py
uv run python scripts/replay_validation.py data/validation/exhausted-meter-notice/capture.json data/validation/exhausted-meter-control/capture.json --labels validation/labels-2026-11-30-exhausted-meter.json --output data/validation/fresh-meter-replay
```

**Decision at the time (superseded by the [new article comparisons](paywall-transfer.md)).** A landing page labeled as exhausted is not an independently observed counter transition or a payment-required hard wall. A second independently labeled current implementation and an inspectable, independently confirmed hard-wall response would test transfer. None requires running down a reader’s allowance.
