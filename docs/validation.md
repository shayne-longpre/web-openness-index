# When is a signal validated?

Implementation and validation are different. **Code exists = Y** means a collector path exists. **Live checked = Y** requires recorded comparisons between independently checked website features and actual collector output. A smoke run without those labels does not qualify.

The [signal table](signals.md) keeps code maturity separate:

| Maturity | Meaning |
| --- | --- |
| MVP | A collector path exists; validation is incomplete. |
| Limited | The code measures a narrower hint than the field name may suggest, or has a known coverage problem. |
| Alias | The field repeats another field; keep for compatibility, not as a separate measure. |
| Ready | The stated scope passes reviewed varied live cases and offline edge cases, with known limits documented. |

`Live checked: Y / MVP` is possible: a small live comparison can pass while coverage remains too narrow for Ready. “Ready” always has a date and scope; it never means all websites are handled.

The [offline handbook](web-openness-review.html) translates these into **MVP** (no matching live baseline), **Testing** (matching baseline, coverage incomplete), and **Complete** (Ready within its published scope). **Reference** fields are duplicate outputs, not additional measurements. Limited is a scope warning, not a progress stage. Access-type tags show relevance, not which clients were impersonated or tested.

## One small validation record

For each signal, save:

1. **Claim:** exactly what is being detected, on which URL or response.
2. **Labels:** expected values, a brief supporting fact, labeler, and date—recorded independently of predictions.
3. **Cases:** multiple positive and negative sites with different implementations, plus relevant ambiguous cases. For numeric/protocol fields, cover distinct values and failure modes instead.
4. **Run:** target, source-network location, configuration, collector revision, and snapshot identifier.
5. **Comparison:** expected versus observed outcome and value; retain every mismatch and unavailable result.
6. **Regression tests:** short synthetic fixtures for malformed, absent, blocked, and truncated inputs, and for each discovered bug.

For a qualified policy clause, a positive boolean is not enough. A live label may require the declaration to cite the selected URL and flag a condition on that same finding (`policy_witness`). The [blinded text test](policy-transfer.md) also checks the governing passage. Neither test establishes enforceability or permission when no clause is detected.

Start with at least two independent positive and two negative sites where applicable. That is a minimum sanity check, not a statistical accuracy guarantee. Add cases for every product/type the detector claims to recognize. A detector with known mismatches is not Ready.

Inspect declarations, raw headers/markup, or documented operator behavior—not just the collector's own output. For a paywall, label the page and whether content is actually blocked; a loaded vendor script is a different claim. Preserve only necessary evidence, not full pages or cookie values.

Keep live comparisons outside CI: websites change. Use offline fixtures in CI and repeat the live cases before changing a readiness label. Publish counts of matches, mismatches, and unavailable cases; do not convert hand-assigned confidence scores into accuracy estimates.

## Current evidence

The [ten-signal pilot](readiness-priority.md) includes the [bounded browser comparison](article-prose-confirmation.md), scoped bot purposes and explicit licenses; the [prior tranche](readiness-access-evidence.md) covers AI root policies and final HTTP responses. Together with the [December pilot](mvp-review.md), [crawler rules](readiness-rules.md), [feeds and HTTP refusals](readiness-access.md), [HTML/DNS](readiness-html-dns.md), [response](readiness-responses.md), [discovery](readiness-discovery.md) and [core](readiness-core.md) tranches and [four additions replayed on saved website responses](readiness-technical.md), **59 fields are Ready; 76 have matching real-site evidence**. The [provider audit](provider-coverage.md) retains its initial label mismatches and unvalidated products. The [earlier record](validation-2026-11-28.md) preserves the unavailable publisher case. These reports overlap: do not sum comparisons as independent samples. Earlier positive `llms.txt` cases remain in the [original review](review-2026-11.md#live-checks).

The original student review lacks per-URL records. Use it to prioritize questions, not to count validation matches. Do not infer correctness from agreement with our own detector output or promote fields solely because tests pass.
