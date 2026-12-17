# Plots to make

## The original dashboard, in miniature

The [original proposal](https://github.com/shayne-longpre/web-openness-index/blob/8e31fd0/README.md) asked who can access a site, under what conditions, through which interfaces, and how that changes. Its hypothesis was that some sites might become harder to crawl while offering more structured access to agents. That is a question, not a finding.

The [Atlas](access-atlas.html) now compares 30 page visits across 22 hosts, including test controls. Use the [crawler view](access-atlas.html#rules) to compare paths and popularity bands.\n\nStart with a **dated site comparison**. A row is a site; a column answers one access question. These are [real rules](../validation/labels-2026-11-29-ai-root.json) from November 28–29, 2026 and [feed evidence](readiness-access.md), not a representative sample.

| Site | Did our scanner fetch the homepage? | AI search: OAI-SearchBot at / | AI training: GPTBot at / | Feed advertised |
| --- | --- | --- | --- | --- |
| Daring Fireball | Yes, HTTP 200 | Allowed by rules | Allowed by rules | Atom |
| LinkedIn | Not visited in this check | Allowed by rules | Denied by rules | Not checked |
| Reddit | Not visited in this check | Denied by rules | Denied by rules | Not checked |

Select a cell to see the exact URL, date, rule or response, and what it does **not** prove. A 200 does not establish readability; a robots rule is not an observed bot visit. Add a **changes** view after a second comparable scan: for example, which sites newly denied training but still allowed search? Later, compare those changes by sector and track verified agent interfaces. The [implementation tracker](web-openness-review.html) answers a different question: which instruments can we trust?

Start with quality checks. Use the [analysis exports](analysis.md), the target list, and validation labels. State the dates, sample, vantage point, method, and denominator. Show unknowns rather than treating them as negatives.

| Plot | What it tells us | Requirement |
| --- | --- | --- |
| Outcome shares by signal | What was observed, missing, skipped, or failed | Include `not_recorded` and domains with no snapshot |
| Expected versus detected labels | Which detectors miss or invent findings | Independent labels; show counts and disagreements |
| Requests and time per domain | How much a scan costs sites and the project | Separate origin, browser, and archive work |
| Crawler-rule matrix | Which named bots are allowed at the tested path | Dated bot categories; rules are not actual access tests |
| Feed, sitemap, and interface discovery | How sites expose machine-readable entry points | Separate candidates from verified usable interfaces |
| Access-related declarations and markers | Where we found payment, login, or challenge evidence | Validated methods; no claim of a confirmed wall from a marker |
| Provider hints versus HTTP outcomes | Whether infrastructure hints coincide with denials | Unknown providers shown; association is not causation |
| Same-site changes across scans | Which observations or missing states changed | Same methods and comparable scan conditions |

No composite score is needed. Do not generalize a convenience sample to “the web,” infer geographic blocking from one location, or interpret absent archive records as proof that content cannot be preserved.
