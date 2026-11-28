# Plots to make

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
