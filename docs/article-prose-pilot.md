# Did the author's paragraphs actually change?

**Yes on HackDown; no on our resource-limited Nicky Case visit.** Both results are meaningful. In HackDown’s [published welcome post](https://lukalafaye.github.io/HackDown/welcome/), the [author’s inline script](https://github.com/lukalafaye/HackDown/blob/b9932569055f55516186c073c791a98344201e08/_posts/2019-01-06-welcome.md#L9-L19) inserts one of seven weekday greetings into the opening sentence. Before the visit, we labeled the insertion and two surrounding phrases. The direct response contained both surrounding phrases but no greeting **as paragraph text**. The browser contained all three. An offline replay of the identical response confirmed that one of the seven complete greetings sat between the two phrases.

The post uses a single HTML `main` landmark, **not** an `article`. The scanner reports changed main paragraphs and leaves article paragraphs unknown: a main region can also be a homepage or directory. It compares complete same-URL HTML at status 200; multiple main regions, an ambiguous article, and unsupported shadow markup are not compared as a fallback. Two direct GETs (robots and page), one browser GET (the document only), no interactions or retries. [Frozen labels](../validation/labels-2026-11-30-welcome-prose.json) · [two values from one live pair](../validation/results-2026-11-30-welcome-prose.json) · [passage and traffic receipt](../validation/receipts-2026-11-30-welcome-prose.json).

## When an essay’s script does not finish

Nicky Case's published essay, *Signal Boosts for Autumn 2025*, has a seven-paragraph “Notes on Polarization” section that the author marks for automatic collapse. In the anonymous, resource-limited browser measurement, the section remained. Both its distinctive opening and its later example were still in article paragraphs, as was the unchanged control paragraph. The raw document grew by 2,791 characters; the article-paragraph fingerprint did not change.

This is **one frozen live prediction, one mismatch**, not an unavailable measurement and not evidence that the author normally leaves the section expanded. The separate, offline diagnostic below shows why the distinction matters.

### Prediction before the visit

The [author's published Markdown](https://github.com/ncase/blog/blob/2e75feceb8743a09a99409e6555c6b89ec7ed369/src/posts/signal-boost-autumn-2025.md) links to an expandable section. The [deployed HTML](https://github.com/ncase/blog/blob/2e75feceb8743a09a99409e6555c6b89ec7ed369/docs/signal-boost-autumn-2025/index.html#L768-L785) contains actual authored paragraphs about forms of political polarization, not just widget labels. On DOM initialization, [page.js starts Nutshell](https://github.com/ncase/blog/blob/2e75feceb8743a09a99409e6555c6b89ec7ed369/docs/scripts/page.js#L327-L368); [Nutshell](https://github.com/ncase/blog/blob/2e75feceb8743a09a99409e6555c6b89ec7ed369/docs/scripts/nutshell-v1.0.5.js#L148-L169) removes the marked section from the initial DOM and offers expansion links. We did not activate one.

The [frozen design](../validation/labels-2026-11-30-article-prose.json) identifies two short passages in that section and one elsewhere in the article. An independent text check asks whether each phrase is found within an article paragraph; it does not infer removal from the aggregate fingerprint. These are DOM facts, not claims about visual accessibility.

| Observation | Opening passage | Later passage | Main-text control | Article fingerprint vs HTTP |
| --- | --- | --- | --- | --- |
| Live, direct HTTP | Present | Present | Present | Reference |
| Live, bounded browser | Present | Present | Present | Same |
| Offline, banner blocked before startup | Present | Present | Present | Same |
| Offline, banner still pending at startup | Absent | Absent | Present | Different |

### What explained the mismatch?

The [author's startup script](https://github.com/ncase/blog/blob/2e75feceb8743a09a99409e6555c6b89ec7ed369/docs/scripts/page.js#L233-L286) draws the banner onto a canvas **before** starting the section-collapsing library. An image request can be marked complete even when it failed. In the offline blocked-banner condition, Chromium raised a broken-image error while drawing it; there were no expanders and the fingerprint exactly matched the live visit. With the same unmodified files but the banner still pending at startup, the drawing branch did not run: there were seven expanders, the section was removed, and the control survived. Neither condition supplied **any** banner pixels. CSS and JavaScript bytes were identical.

This establishes a sufficient explanation on the pinned source, not a console trace of the live visit. The author's [banner metadata](https://api.github.com/repos/ncase/blog/contents/docs/content/media/sb/thumb.png?ref=2e75feceb8743a09a99409e6555c6b89ec7ed369) lists 1,165,058 bytes, exceeding both the per-response and total browser ceilings. The file was not fetched. There was no retry, budget increase, or normal-browser comparison. The offline positive is **not** a second live observation.

### Footprint and receipts

One URL, one direct pair (robots 404, article 200), one browser navigation (200), eight authorized same-origin requests including the document and seven styles/scripts, zero third-party requests or interactions. The browser blocked 49 other attempted requests and transferred 377,836 bytes. Design ceilings: 10 browser requests, 250,000 bytes per response, 500,000 total, 20 seconds. Capture started at 02:05:32 UTC on December 1, 2026 (November 30 local time). The two offline conditions each served eight local files, 321,084 source bytes, without publication traffic.

- [Live comparison](../validation/results-2026-11-30-article-prose.json) and [live receipt](../validation/receipts-2026-11-30-article-prose.json): run ID, scope, footprints and fingerprints.
- [Offline diagnostic](../validation/diagnostic-2026-11-30-article-prose.json): SHA-256 for every archived file, browser errors, passages and controls. The live HTTP HTML and the publisher's pinned HTML have the same SHA-256: `298101a9786b8b40eed171c2a24fcfb5e7203d1b7daf3322688dc67d9c5fb1e0`.
- [Replay helper](../scripts/replay_article_prose.py): `python scripts/replay_article_prose.py --prepare` retrieves only the eight pinned GitHub files, never the live publication. Then `python scripts/replay_article_prose.py` runs Chromium offline against intercepted routes. No live capture is needed to reproduce the diagnostic.

### Readiness boundary

This experiment supports the narrow interpretation **“did this eligible, same-URL article's normalized paragraphs differ between these two captures?”** The independent passage witnesses agree with the reported value, including when the intended startup behavior failed. Previous [live MDN controls](readiness-browser-article.md) cover a generated paragraph annotation and a static article. Neither those controls nor this pilot establishes that an unrestricted browser, a human reader, or a paywalled page would have the same experience. Unavailable or ineligible bodies must remain null. On this tranche alone, do not promote the broader browser-versus-HTTP field or count the offline positive as live evidence of changed authored prose.
