# Did the policy reader work on real HTML?

We checked two authors who make opposite statements. The [labels](../validation/labels-2026-12-01-policy-html-pair.json) were committed before the fixes. Each author received two requests from the scanner: robots.txt and the selected public policy. No browser, retries, model training or linked terms requests. This checks reading a known policy URL, not discovering it from the homepage.

| Page | Author’s position | First live result (repair 2) |
| --- | --- | --- |
| [Rolfje — AI Policy](https://www.rolfje.com/ai-policy/) | Permits crawling and model training on original text with credit and provenance. | Neither restriction was reported. Both agreed; this output does not itself establish permission. |
| [Oh Sew Fearless — AI and Crawlers](https://www.ohsewfearless.com/ai-and-crawlers/) | Welcomes search and cited answers, but prohibits scraping and using the work to train models. | Both whole-scan results were **skipped**. The linked terms were outside budget, but the complete page itself already contained the relevant clause. |

**Why the second case matters.** The selected response returned 200, was not truncated, and contained the author’s prohibition in ordinary text. Running the production text reader on that response found neither restriction. This was both an unavailable whole-scan judgment *and* a real miss on the text we had. Calling it merely a skipped request would hide the bug; calling it permission would be worse.

[Live comparison](../validation/results-2026-12-01-policy-html-pair.json) · [Request counts and response hashes](../validation/receipts-2026-12-01-policy-html-pair.json). Neither page is republished.

**After repair 3, replaying those same bytes matched all four decisions.** The two Rolfje grants stayed negative; the two Oh Sew Fearless restrictions were detected. This [offline replay](../validation/results-2026-12-01-policy-html-v3-replay.json) added no requests and was not an independent confirmation.

**Final unseen live page: [Artiga Partners’ policy](https://artigapartners.com/ai-policy/).** The publisher distinguishes limited retrieval for citation from bulk collection and training that require written authorization. Both [predeclared labels](../validation/labels-2026-12-01-policy-html-confirmation.json) expected qualified restrictions. Robots and the policy each returned 200, without redirects or retries. Both [whole-scan decisions](../validation/results-2026-12-01-policy-html-confirmation.json) were skipped because the linked terms could not be fetched under the two-request limit. The complete selected HTML itself contained the consent condition and the list of prohibited uses; the selected-page reader produced **neither** rule. This is an extraction miss, not a blocked site and not consent. [Response receipt](../validation/receipts-2026-12-01-policy-html-confirmation.json). No second attempt or substitute publisher.
