# How much article text arrived?

**Ready for static evidence, 17 December 2026.** A long response can still be a preview. The [reader probe](../src/web_openness/reader_access.py) keeps three facts separate:

| Evidence | [Pilot](static-pilot.md): 47 complete follow-ups | 12 earlier contrast pages |
| --- | --- | --- |
| Paragraph text | 24 substantial, 2 short, 4 empty, 16 ambiguous, 1 over limit | 6 substantial, 3 short, 3 ambiguous |
| Publisher says the work is free | 3 yes, 4 no, 38 unstated, 1 ambiguous, 1 over limit | 12 unstated |
| Recognized access notice | 1 subscription, 45 none detected, 1 over limit | 6 paid, 2 sign-in, 1 free signup, 1 subscription, 2 none detected |

The Baltimore Sun returned no counted paragraphs, Harvard Business Review returned 374 characters and The Nation returned 11,973. **All three declared the work not free.** None of these readings establishes what a browser renders or what a reader can finish.

## What counts

- Count normalized text in paragraph tags in a single article, or the only article with a main heading. Skip hidden and unrelated regions and matched notice-only paragraphs. **Substantial** means at least two paragraphs and 400 characters; **short** means some text below either threshold; **empty** requires an identifiable article.
- For a main region or nested articles, require a single matching publisher-declared article type, URL and heading, plus substantial text outside lists, related cards and labeled comments. The heading may match the social title or the structured headline linked to that URL. Unusable, challenged or oversized inputs are not evidence of an empty article.
- Read the primary work’s structured free flag separately from supported English access prompts. A subscription prompt alone does not establish a price. A sign-in prompt can coexist with another notice; contradictory paid and free prompts are ambiguous. Unrecognized wording and client-side gates can be missed.

## How we checked

An automated source review used a separate DOM parser and inspected the saved markup before the comparison run. It covered **every** complete pilot follow-up, plus earlier login demos, publisher notices and negative controls. Some cases were already known from development; this is not a blind human benchmark or an estimate of accuracy across the web. The pilot's two refusals and one redirect remain outside the HTML denominator.

The first pass matched **57 of 59** frozen labels on all three fields, including the over-limit case. The December 22 replay matched **55 of 59**. It preserved the two original abstentions and identified two more stories previously marked unknown. The [original labels and review](../validation/reader-benchmark.json) keep all four disagreements:

- DigitalOcean’s first count included a hidden 269-character block. Without it, the main region had 372 characters, too little to identify it as article text.
- Brookings supplied separate page and news-article records without linking them as one primary work. Neither declared a free flag, but the probe correctly left the choice of work unresolved.
- Inquisitr placed related cards inside the story. Excluding those cards left 15 paragraphs and 3,364 characters.
- Watts Up With That used a different social title. Its structured article headline matched the main heading. Excluding 46 paragraphs of reader comments left 97 paragraphs and 14,473 characters.

Counting independently with Chromium matched both newly resolved stories. A second source check had already verified counts on the original 37 countable pages. At The Nation the alternate parser repaired markup across the closing article tag, adding 12 related-story paragraphs. Stopping at the source boundary confirmed 32 paragraphs and 11,973 characters.

Run `uv run pytest -q tests/test_reader_benchmark.py tests/test_reader_access.py`. The [benchmark](../tests/test_reader_benchmark.py) checks the [published pilot results](../validation/static-pilot-results.jsonl) and replays 11 reduced examples with neutral replacement prose through the scanner. With retained responses it also verifies all 59 UTF-8 text hashes and replays the original HTML at the final URL. The transport supplies a permissive robots file and a 200 HTML response to isolate extraction. No live calls, credentials or browser sessions are involved.
