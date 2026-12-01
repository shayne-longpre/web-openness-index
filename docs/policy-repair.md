# Policy clause repair: reused development evidence

This repair used only opened panels, disclosed failures and older historical controls. The original
manifests, labels, source hashes and splits remain unchanged for provenance. The immutable v1 and
v2 reports retain the rules that produced them; v3 has its own compact regression receipt. None of
the v3 results below is fresh validation.

## What changed

The production parser handles direct clauses and bounded plain-text lists. A finding requires an
operative restriction, publisher material and the measured activity in the same clause or governed
item. V2 added passive restrictions, strict prohibitions, negative agreement lists, soft-wrapped
clauses, conditional crawler grants, LLM training corpora and explicit adjacent exceptions.

V3 adds four narrow grammar cases exposed by the opened evidence: institutional reader subjects,
scraper/tool restrictions, hyphenated `machine-learning`, and commercial-use qualification. It can
also resolve `none of it may be ...` to publisher material in a few preceding sentences. That
lookback is used only for a negative anaphor and rejects author grants, third-party work and user
data, messages or accounts. Qualification still comes only from the operative clause, its bounded
list governor or an explicit adjacent explanation or exception.

The parser abstains on publisher-authored AI use, affirmative or opt-in grants, bare model/training
language without an AI term, activity named only inside an exception, reported examples, generic
scraping mentions and prohibitions about a different subject. Tests include competing grants and
account restrictions, a new heading that ends a prohibited list, and unrelated qualifiers.

Policy discovery also ignores a same-document link after fragment normalization, so a page does
not spend its bounded follow-up request fetching itself. A distinct same-site policy link remains
eligible. V3 does not change request budgets or link discovery.

## Development results

The immutable [primary v1 receipt](../validation/results-2026-12-01-fresh-policy-panel.json)
recorded **8/13** span-supported decisions for each field, including no false positives but misses
on every explicit AI restriction. That failure was preserved before the primary labels and spans
became development input.

The [primary v2 receipt](../validation/results-2026-12-01-primary-repair-v2.json) replays the same
complete, hash-matched sources through the production linked-policy path with mock transport and
zero live requests. It records **13/13 comparable scraping decisions** (nine restrictions and four
abstentions) and **13/13 comparable AI decisions** (five restrictions and eight abstentions), all
supported by the labeled spans. One document remains incomparable and unscored for both fields.
The PLOS mining grant and separate model-license grant still produce no restriction.

The [original-panel v2 receipt](../validation/results-2026-12-01-policy-repair-v2.json) retains
**11/11 comparable decisions for each field**, matching the earlier
[v1 development receipt](../validation/results-2026-12-01-policy-repair.json). Raw Story's
commenter-only page remains incomparable and unscored.

After the v2 reserve score was recorded, its written-consent miss was disclosed. V3 restores that
qualifier and replays at **6/6 for each field**. The opened complete-HTML pair also replays at
**4/4**: the two conditional grants still abstain, while both restrictions in the other page are
detected from the page itself within the original two-response budget. Linked terms are not fetched.

V3 retains **11/11** matches for each field on the original panel and **13/13** on the primary.
The separate historical secondary controls now match all **7/7 comparable decisions**; two other
entries remain explicitly not comparable. This resolves the known Nextcloud and Kickstarter
scraping misses and Elsevier and Wiley AI misses without changing their labels. The PLOS mining
grant and model-license grant still produce no restriction.

The compact [v3 regression receipt](../validation/results-2026-12-01-policy-regression-v3.json)
pins the implementation, manifests, archive and local input hashes. It is deliberately smaller
than another set of case-level reports.

V2 locked production hashes:

- `policy_signals.py`: `f538725ff9fdfcd3b43a9157af8367cc1554e1297834c5cb9dfa771dbed194a9`
- `policy_clauses.py`: `38a47b7e6b8d35ec5b1cc84f641e5390b9335c9c07ce85964e83f73a51a5073f`

V3 locked production hashes:

- `policy_signals.py`: `f538725ff9fdfcd3b43a9157af8367cc1554e1297834c5cb9dfa771dbed194a9`
- `policy_clauses.py`: `da2788dd93324c4a3b98fa9acc9714392ce16ad8330c29c47363808480cefc6c`

Those are the tested rule bytes pinned at commit `92de35f`. A presentation-only formatter may
change the file hash; the historical receipt and integrity test intentionally retain the tested
v3 hash.

Reproduce locally with the original pinned archive:

```sh
uv run python scripts/replay_full_policy.py \
  --archive /private/path/to/tos.zip \
  --output /tmp/original-policy-repair-v3.json
uv run python scripts/replay_fresh_policy.py \
  --archive /private/path/to/tos.zip \
  --panel validation/fresh-policy-panel.json \
  --lock-signals f538725ff9fdfcd3b43a9157af8367cc1554e1297834c5cb9dfa771dbed194a9 \
  --lock-clauses da2788dd93324c4a3b98fa9acc9714392ce16ad8330c29c47363808480cefc6c \
  --prior-plos-excerpt data/validation/publisher-policy-clause-inputs/plos-tdm.html \
  --output /tmp/primary-policy-repair-v3.json
uv run pytest -q tests/test_policy_repair.py \
  tests/test_publisher_policy_scanner.py tests/test_policy_signals_probe.py
```
