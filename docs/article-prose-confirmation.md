# A published article changed its own prose

**Brianna McHorse's explanation disappeared from the initially rendered article; her earlier observation about writing stayed.** The [author's article](https://bmchorse.com/posts/using-nutshell/), dated February 15, 2025, shows how she marks a section for automatic collapse. One anonymous, no-interaction visit on December 1, 2026 UTC matched that prediction. Both direct HTTP and the browser returned 200 at the same URL. This was not a paywall, a missing article, or an inference from document length.

| Preregistered passage witness | Direct article paragraphs | Initial browser article paragraphs |
| --- | --- | --- |
| Author's explanation of how to mark the hidden section | Present | Absent |
| Earlier passage about the effort required for clear writing | Present | Present |

The [frozen design](../validation/labels-2026-12-01-mchorse-article.json) identifies the two short phrases and the [library’s section-processing mechanism](https://github.com/ncase/blog/blob/2e75feceb8743a09a99409e6555c6b89ec7ed369/docs/scripts/nutshell-v1.0.5.js#L148-L169). The independent witness check searches text in actual article paragraphs, not code examples or scripts. The ordinary scanner separately compared the paragraph fingerprints and reported `article_paragraphs_changed: true`. The serialized document grew by 28,416 characters despite the paragraph disappearing. We did not open the section or test what could be read after interaction.

### Eligibility and footprint

Before the first HTTP attempt, we required a complete HTTP 200 HTML response at the registered URL, exactly one explicit article, both named passages and a unique, explicitly declared same-origin Nutshell script. We had the author's dated explanation but no verified source repository for this particular site; we did not assume the commonly recommended third-party CDN would be eligible. The direct HTML passed and declared `/nutshell.js`. The collection helper then allowed one browser request each for that document and that script, subject to the ordinary robots, byte and time limits. If any prerequisite had failed, the browser would not have launched.

- Frozen label SHA-256: `8d06a71c9ea0dbabd26721a82bb7220f91f4008d430a95b1960b247311dd4727`. File modification time: 04:46:37 UTC (local clock, not an independent timestamp). Run: 04:46:47–04:46:55 UTC.
- Production footprint: two direct requests (robots 404, article 200); two browser requests (document and script), one other request blocked, zero third parties, retries or interactions. Browser transfer: 251,204 bytes; ceilings: 250,000 per response and 500,000 total.
- [Machine comparison: 1/1 match](../validation/results-2026-12-01-mchorse-article.json) · [capture receipt, hashes and both passage readings](../validation/receipts-2026-12-01-mchorse-article.json). This single selected page is not a prevalence or population-accuracy estimate.

### What this adds

**Ready scope:** Did normalized paragraph text differ between these two eligible captures? The unchanged Nicky Case result disagreed with a prediction about how the site would behave, but not with the independently checked passages in either capture. A disagreement between the scanner and the captured passages themselves would block this promotion. The broader question—what every reader can access—remains unvalidated.

This is a changed *author-written explanatory paragraph* in a directly identifiable article. The [MDN pair](readiness-browser-article.md) previously separated a generated annotation from an unchanged page, and the [LetterHarbor free article](../validation/results-2026-11-30-article-paragraphs-confirm.json) supplied another unchanged control. Keep the [Nicky Case mismatch](article-prose-pilot.md): a different deployment of the same library left the intended section in place in a bounded browser, a result corroborated by its own passage witnesses. These are distinct publishers, not two independent implementations of Nutshell. The new positive confirms the narrow measured DOM change; it does not validate the intended behavior of arbitrary websites, all content or all browsers. Missing or ambiguous article bodies are not negatives.
