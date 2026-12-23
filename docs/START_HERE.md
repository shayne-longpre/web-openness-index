# Start here

**Who can access a website, and on what terms?** A publisher might let search engines index a story, ask training crawlers to stay out, offer an assistant a search tool and ask readers to pay. We record each separately. Repeating the same checks later will let us measure change.

**[Open the Access Atlas](access-atlas.html)** — on GitHub, download the raw file and open it locally. Or run `python3 scripts/build_atlas.py` from the repository root. The page bundles its charts, questions and examples. Source links require repository access.

## What changed since the manual review?

- **Sample.** We drew 1,000 domains across three popularity bands in the Chrome UX Report. We check the listed landing page and, where possible, a linked content page. We do not assume the homepage represents the whole site.
- **Collection.** An identified, rate-limited crawler checks site rules first. We replay saved pages in Chromium and Chrome to see what changes when scripts run. A refusal is a result; a failed lookup is still unknown.
- **Measures.** We turned the review into 37 questions about readers, crawlers, reuse, assistant tools and delivery. The Atlas separates a site's stated rules from what actually happened on our visit.

## Read the pilot in three minutes

Start with **Every site** on the Pilot tab. Change **Compare across** to see the full sample. Expand any question for its definitions, then use the [scorecard](../validation/chrome-update.md) for exact counts.

1. **Did the site answer?** A page, an explicit refusal and a failed connection tell us different things. A refusal answers what happened to our request; it tells us little about a human reader.
2. **Which questions have answers?** Read [coverage by question](../validation/chrome-update.md#coverage-by-question). Bold marks the ten core questions. “Now” counts direct answers, including completed checks that found no clue. “Open” means unresolved, not unrestricted. “N/A” means a required feature was demonstrably absent.
3. **How strong is the evidence?** See [browser checks](../validation/chrome-update.md#what-could-we-verify-in-a-browser). Two browsers can agree on the same incomplete copy. A visible notice may not block anything. No tools found in a browser that lacks tool support is not a negative result.

The full panel stays fixed, including refusals. The second comparison keeps the **same 583 sites** that originally returned usable pages. This lets us see improvements without quietly dropping hard cases. The count of usable pages today can differ.

## What is ready to share?

Share the [sample design](crux-sample.md), [aggregate findings](../validation/chrome-update.md) and [methods](pilot.md). The Atlas compares pilot findings and selected examples, not population estimates. Keep raw responses, domain-level records, review files, local paths and credentials private.

Today's strongest evidence concerns published rules, response headers and declarations in the initial HTML. We cannot yet estimate how many ordinary visitors could finish reading a story or how often an assistant could complete a task. No overall openness score is justified.

## First contribution

1. Follow the [offline setup](../README.md#start-offline). Compare the examples in [the crawler panel](../validation/access-panel.json) with the test output. Which rule applies to an unnamed bot?
2. Pick one unresolved question. Write the expected answer for a real example and a misleading look-alike before running the detector. For example, a newsletter form can contain “signin” without asking for login credentials.
3. Add a small, sanitized fixture and a test for missing evidence. Follow the [code map](architecture.md#the-1000-domain-pilot) and [validation rules](validation.md). Run `make check`.

Next research priority: compare a small set of permissioned, fully loaded pages against the bounded browser on the **same page version**. Record which paragraphs appear, which notices actually prevent reading, and which tools register. Count disagreement and missing cases, not just matches. Avoid scaling until the result is interpretable.
