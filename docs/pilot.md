# What can people and machines access?

[Open the Atlas](access-atlas.html) · [Latest results](../validation/chrome-update.md) · [Sampling](crux-sample.md) · [Original benchmark](mvp-review.md)

The pilot keeps the 20 original checks and [four additions](readiness-technical.md).
It adds 13 focused questions: three about readers, three about crawler rules, one
about licensing, one about search and five about browser tools. These overlap the
120-field registry. They are not 37 independent scores or 37 validated classifiers.

## What the last review changed

**20 of 37 questions** have answers on every one of the original 583 usable
sites and on all 582 usable sites today. Of the latter, 580 have all ten core
answers. The [scorecard](../validation/chrome-update.md) keeps both groups and
the original 1,000 domains visible.

- **Clear outcomes: 839, unchanged.** Four pages counted as usable were
  challenges served with HTTP 200. We now count 582 usable pages and 257
  clear stops. The original status codes and measurements are preserved.
- **Landing pages: 60 → 61 checked findings, 9 → 10 complete renders.**
  One previously recovered page passed in both browsers after a rules check,
  one page request and one stylesheet. All three requests were over ten seconds
  apart. Both browsers showed the same 3,363 characters. Only three of the ten
  complete renders loaded without even a missing image, font or media file.
- **First screen.** Of 308 matching saved visits, 278 gave the same nonblank
  text in both browsers. On 235, at least one matching text run was in view.
  A menu counts. Seven previously missing views were recovered, but none
  established that a barrier or tool was absent.
- **Linked pages.** Of 105 saved pages, 70 had comparable paragraphs, 64 gave
  stable pairs and 33 passed both parsers' checks. Of those, 31 matched the
  current visit and six overlapped the landing results. That adds **25 distinct
  sites**, for **86 of 582** with a checked browser finding on either page.
  One article changed only when scripts ran. All 33 lacked some active files.
- **Landing paragraphs.** Both browsers found the same result on 34 landing
  pages, including ten larger documents checked offline. All 34 lacked active
  files. Nineteen additional candidates yielded no new confirmations.
- **Tools.** We enabled experimental WebMCP in Chrome and compared its native
  tool list with Chromium's registration events. On 17 of 18 positive pages,
  both reported 12 tools with the same name-based categories. Withholding the
  verified script reduced all 17 counts to zero. These stores shared **one**
  script; they are not 17 independent implementations. No tool was called.
  This does not establish default browser support or a complete inventory.
- **Sign-in clues.** Of eight older hits we could replay, four had visible
  credential fields, three had only sign-in-like form addresses and one had
  no visible form. None proves that a user had to sign in to read.
- **Moves.** Of 58 cross-site redirects, 34 moved a rules request, not a page.
  Of 24 page redirects, seven were permanent. The old records omitted destination
  hosts. New visits retain only a validated host for simple HTTPS root-to-root
  or rules-to-rules moves. A migration candidate requires a permanent page
  redirect, the same earlier destination and one shared, dated Wikidata website
  listing. It never authorizes a visit or transfers an answer.

The main bottleneck is missing browser input, not the number of parsers. A useful
next comparison needs known complete pages and expected visible outcomes. The
[reviewed library test](#reviewed-library-test) is narrower: it asks whether
specific missing files explain a disagreement.

## Second pass: separate what the site says from what we saw

The [follow-up](../validation/chrome-update.md) includes previously screened sites.
Topic alone, including adult content or gambling, never rules out a visit. Explicit
opt-outs and individual no-visit instructions still apply.

- **Rules.** Of 540 original requests, 423 returned readable policies, two returned
  empty or comment-only policies and 11 returned 404. We checked all 11 landing
  pages: nine were usable, two redirected. We do not infer why a file is missing.
- **Unclear rules.** The other 104 comprised 42 refusals (403 or 406), 29 challenges,
  18 connection or DNS failures, six redirects and nine unusable responses.
  Two of the nine were plain rules labeled as HTML. We decoded them offline.
  We evaluate named and wildcard rules without posing as those bots.
- **Redirects.** Follow bounded HTTPS home and locale paths, including bare/www
  changes after checking the destination's rules. A rules alias stays a rules
  request. Stop on ambiguous destinations, loops, account paths or another site.
- **Browser.** The comparison pilot requested a second copy and up to three
  scripts or styles. The expansion renders the verified original with up to six
  first-party files, including declared preloads and stylesheet imports. Both
  compare paragraphs before and after rendering. Only the former can compare
  server responses. Neither is a personal Chrome session.
- **Assistant.** Inspect the visible page for readable paragraphs, forms, search,
  question fields and registered tools. Check advertised interfaces separately.
  Do not send prompts, submit forms, run tools, log in or load media.

## How to read the scorecard

Start with **how many questions have an answer for every domain**. A positive
or a completed negative counts. Inapplicable, partial and unknown do not.
Thresholds use exact counts. The second table follows the same 583 sites that
returned usable HTML in the first saved round, even if later visits fail.
The ten bold questions are a fixed screen for reader barriers, bot rules, reuse
and assistant interfaces, not a score for how open a site is.

Before scaling, aim for **clear web outcomes on 99% of the full sample** and
**99% of applicable static questions answered on usable pages**. These are
coverage targets, not accuracy claims. Separately compare what Chromium shows
with independent observations. A missing script can hide a barrier or a tool;
a partial render cannot establish absence.

1. **Reach.** Count sites checked, not DNS lookups, browser assets or retries.
2. **Clear outcome.** Either we received usable HTML, or a policy or HTTP response
   explained where the visit stopped. A challenge is evidence about our request.
   It does not establish what a person or a different bot would see.
3. **Clean collection.** Keep those explicit stops, but require a complete browser
   render for HTML. Report these two parts separately: a sample with more refusals
   can have a higher clean rate without a better browser.
4. **Evidence.** Of the 37 questions, 30 are static, four rely on rendering, two
   concern a selected work or link, and one uses DNS. Only a documented missing
   prerequisite makes a check inapplicable. Report coverage on usable pages as
   well as across the sample. A missing input is not a negative result.

Use a single visit per domain plus separate DNS. Keep earlier observations in
the “ever measured” column. A timeout, an unreadable reply or a script error
does not identify who was at fault. External scripts and local size or request
limits are restrictions of this study, not restrictions imposed on visitors.

## What changed in the December 22 trial?

**More files did not produce more complete renders.** Of 50 sites, 29 returned
usable HTML. We tried both settings on 25, and 24 yielded two snapshots. On
those 24, Chromium received 64 files under the original setting and 96 under
the expanded one. Nine pages got more files. Visible text grew on three and
shrank on four; this alone says nothing about access. The same one page met
the full-render checks in both settings. Our limits blocked a script or style
from another origin on 22. None of the 50 returned a rate-limit response.

We selected 11 links. A 403 stopped one visit before we requested the link,
another link returned a challenge, and nine returned HTML. Two had an identifiable
article: one with substantial prose, one without paragraphs. The other seven are
unknown, not paywalls. The next comparison should test whether the missing files
actually change article text, access notices or tools before raising file limits.

- **50 sites, chosen before visiting.** The next 50 scheduled domains (follow-ups
  222–271) stay in the trial even if refused, redirected or interrupted. On usable
  pages, two fresh Chromium contexts share one verified response and a file cache.
  The original setting allows six files on the page origin. The expanded setting
  recognizes more versioned files and one declared same-site asset host, subject
  to its own robots policy. The two runs together have 12 extra request slots,
  including that policy check. No third-party sites, credentials or form actions.
- **One content link.** The new selector also recognizes linked headlines, public
  locale pages, discussion threads, documentation and wiki entries. Choose once
  before checking permission. No replacement after a denial. Keep landing and
  linked-page evidence separate; article prose comes from the linked page when
  checked. Products and account or transaction pages are not article samples.
- **Redirects.** Resolve relative destinations against the actual response URL.
  Recheck policy on a host change. Report the final stopping reason once, whether
  at the rules file or the page. Never reconstruct a discarded destination.
- **Declarations.** A complete page can lack both a license and a subscription
  statement even when the main work is ambiguous. Record only the absence of the
  specific field. Malformed or incomplete declarations remain unknown. A replay
  must match the host, time and exact page bytes; it never overwrites a receipt.

Run `.venv/bin/python scripts/pilot_work_sample.py` offline to compare the three
selectors on 319 saved landings with the same draw seed. The number with an
allowed link rose from 112 to 135. Of the new draws, 90 retained the same URL,
11 changed and 35 were new. Twelve prior draws disappeared, four with article
evidence. New destinations do not inherit old labels.

Version 3 keeps all 136 second-round picks and adds a fallback for products,
guides, discussions and media. Permitted links rose from 135 to 151. With
`--check-links`, Chromium confirmed all 16 extra URLs in the saved HTML:
14 products, a guide and a video. This verifies the link, not the destination.
On the full panel we can also compare a newly selectable path against the
original saved rules. Never substitute it for a previously selected work.

Add `--check-prose` to compare the saved labels with Chromium's HTML parser
without running page scripts. Of 105 original linked pages, **68 now have an
identifiable article, up from 59**. All twelve additions matched a separate
DOM count of paragraphs and characters. Three former positives were products,
confirmed by price or cart markup. Two still had that original visit in the
current panel; the third already had a newer visit.
The simpler single-article comparison applied to 39 pages (29 substantial,
eight short, two empty). A long excerpt does not establish free access.

The [reference tests](../tests/test_browser_reference.py) compare the observer
with ordinary Chromium on controlled pages, including a hidden gate, a scripted
gate and a broken script. This verifies the method on those examples, not
completeness on live sites. Count only matched pairs for setting comparisons.
The trial predates two fixes for asset hosts: isolating TLS connections even on
shared IPs and forwarding the browser's requesting origin on eligible cross-origin
requests. Both are tested locally; neither has been credited as a live improvement.

## How close is this to a reader's browser?

**New visits.** Starting at follow-up 347, installed Google Chrome and the
research Chromium build share one verified response and up to six additional
file requests, including any separate policy lookup. Chromium runs first;
Chrome can reuse those files and use any remaining slots for a broader set of
declared assets. Identical HTML does not imply identical scripts. Chrome has a fresh profile,
its usual feature flags and an online connection state. All outgoing requests
still go through the identified study client or are blocked. It does not use
personal cookies, click prompts or submit forms. We compare the exact visible
text and four kinds of notices, then discard the text and comparison hashes.
Chrome checks again after 1.25 seconds to catch delayed notices. Linked pages
are also displayed from their existing HTML, without extra requests.
Starting at follow-up 397, a 2,048-event ceiling stops runaway loops inside an
individual page. These are local browser events, not permission for more GETs.
From 422 on, an interrupted file request keeps its slot and stops the
comparison. An address change ends the observation, even if the site's code
only rewrote the address. Neither is classified as a refusal.

**Current checks.** Enhanced pairs now repeat the stability check in both
browsers. We compare the same response, time, files and text, then use a second
parser to check that the paragraphs were laid out. We discard the text. Earlier
visits lacking those checks are not upgraded.

**First-screen replay.** We ran both browsers on 313 saved landings without
fetching files. Four challenges and one superseded visit are excluded. Each
browser samples text twice, 300 ms apart. We require identical nonblank text and
a matching run of at least 12 letters or digits whose line fragments are inside
the viewport and whose midpoints hit their own element. This can miss small
labels and cannot rule out visually obscuring overlays that pass clicks through.
Five local replays hit the 2,048-event limit and one attempted navigation. No
limit was raised. A linked-page check is narrower: each browser must find a
paragraph fragment at the front to count a first-screen hit, not necessarily the
same fragment. Neither measure is a full-page reading test.

**Independent draw.** `scripts/pilot_browser_benchmark.py --replay` compares
stock Chrome and the observer on saved copies from 20 predetermined sites per
popularity band. Missing pages stay in the sample. Run
`scripts/pilot_assets.py --compare-priority` for a separate comparison of file
order on 20 cached pages. Both commands are offline.

**Original landings.** `scripts/pilot_browser_benchmark.py --landings` gives
Chrome and the collector exactly the same HTML on all 319 first-wave pages,
without external files. Check agreement when at least one observer saw text
or a notice. Two blank screens are not a successful comparison.

**Would a bigger budget help?** Run the same script with `--budget`. Of 319
landings, 251 named an external site for a script or stylesheet; 184 listed
over 12 distinct files. Under the same-site URL rules, 15 pages fit six
requests and 20 fit twelve, including a sibling host's rules lookup. These are
declarations, not a network trace: browsers can skip files or discover more.

**Saved pages.** `.venv/bin/python scripts/pilot_reference.py` compares 105
linked pages and 20 landings with verified saved files. Both browsers are
offline. Chrome uses its native defaults and a separate visibility check.
The study browser enables experimental WebMCP support. Matching views can
both be incomplete, and an unsupported API cannot show that no tools exist.
The [scorecard](../validation/chrome-update.md) keeps this comparison separate
from the new visits and the earlier file-budget experiment.

Of 125 pages, 122 produced both views. Text matched on 118–119 of 119
nonblank pairs across runs. Both agreed on the same four notice categories on
all 122 pages (six positives). Every pair lacked at least one active resource.
This measures replay consistency, not what an unrestricted visitor could read.

In the earlier 125-page replay, 64 of 105 linked pages had article paragraphs, three had
an identifiable article without paragraphs and 38 were ambiguous. Of the 64
with prose, 62 yielded both browser views. On 56, all static paragraphs
appeared in order in Chrome's rendered text; six matched only partly. This
comparison normalizes whitespace and never reuses a text occurrence. It
cannot establish whether an overlay obscured text or a preview was complete.

On nine pages an exact paragraph match intersected the first 1,280 × 720
screen. On all nine, at least one such paragraph was the hit target at its
visible midpoint. This checks a single point, not visual readability. We
did not scroll, click or infer a barrier on the other pages.

**Tool loading.** Run the same command with `--adapter-budget`. On the 17
stores with one shared, integrity-pinned WebMCP script, ordinary scheduling
exhausted all six slots before it ran. Reserving one slot for the page's own
request exposed tools on all 17 stores. Withholding the module yielded no
registrations. The experiment used stored files only, invoked no tools and
did not change the live method. Reserving a slot can displace a different
script; it is not evidence of a more complete page.

## What the first wave found

- **Readers.** Five second pages had payment clues absent from their homepages.
  Four declared the work non-free; two contained paywall markup. One had both
  clues; the other page with markup explicitly declared the work free.
  Neither tells us whether a particular reader could finish the work.
- **Crawlers.** Of 125 selected links we could compare without visiting them,
  four added exclusions for our ten named bots and one lifted exclusions.
  Twelve paths were recovered for comparison only; they were not new visit targets.
  Each comparison uses the same site's rules and includes wildcard defaults.
- **Assistants.** A search form registered in Chromium. Another 17 stores referenced
  the same tool library. It registered 12 tools in each replay. The names suggested
  four read tools, one search, one question-answering tool, three actions and three
  unclear cases. Four carried a read-only hint. We didn't execute any tools.
- **Paid machine access.** Public DNS showed 16 corroborated TollBit clues and 12
  conventional hostnames without corroboration. Neither establishes a price or a block.

These are observations from a screened pilot, not estimates for the web.
The [full table](../validation/chrome-37.md) reports where the code could answer each
question. A completed search for a clue is not a verified conclusion about access.

## First-wave baseline

| Best available source | Domains | Interpretation |
| --- | ---: | --- |
| Project observations | 539 | At least one check from 506 new visits or 33 prior exact-host visits |
| Historical evidence only | 271 | 241 from the December archive, 30 more from November |
| Neither | 190 | 188 held out of live collection, one interrupted, one without a matching prior measurement |

Only **319** had usable project landing pages. Of those, the median was **29 of 37**
checks measured; **115** had at least 30. No domain had every applicable check
resolved. Of 108 selected links in the new panel, 107 qualified for a request.
105 returned usable HTML, one redirected and one returned a server error. We could
identify an article region on 59 of those 105 pages. The rest are not 46 paywalls.

## What we can learn without visiting a site

Run `.venv/bin/python scripts/pilot_profiles.py` with the pinned panel and screening
file. It needs no website responses or credentials. Optional [catalogs](site-catalog.md)
add context; missing sources never turn into zero traffic or zero corpus exposure.

- **Address.** The [IANA registry](https://data.iana.org/TLD/v1/tlds.json) identifies
  the ending; the Public Suffix List separates `.co.uk` from a private hosting boundary
  like `github.io`. A country code describes a namespace, not where the owner lives.
- **Popularity and training data.** Keep the chosen Chrome origin's rank band,
  the exact domain's Tranco position and the published or sampled corpus counts
  separate. Counts sum observed hosts only, respecting private tenant boundaries.
- **Purpose and topic.** A store can cover sports; a sports site need not be a
  store. Resolve each field separately: prior exact-host reviews, then [directory
  estimates](domain-review.md), then historical labels. Equal-strength conflicts
  stay blank. Keep every supporting source and flag disagreement across levels.
  On 71 deliberately difficult earlier cases, Dir Bear matched both reference
  labels exactly only 18 times. This is a warning about fit, not an accuracy estimate.

Optional reference lookups contact the directories only. After the first profile
build, `scripts/profile_wikidata.py --collect` requests explicit website and entity
types ([P856](https://www.wikidata.org/wiki/Property:P856) and
[P31](https://www.wikidata.org/wiki/Property:P31)) in batches. Rebuild the profiles
afterward. `scripts/pilot_profiles.py --radar-limit 5` uses the [Radar credentials
and terms](reference-sources.md) for up to five uncached lookups; a bucket is not a
category. Do not use either type of lookup to authorize visits.

## How the first wave worked

1. **Replay saved evidence.** Match the exact origin and verify response hashes.
   Separate site policy from what our client received. Keep a refusal at the rules
   file separate from a refusal at the page. Don't read a challenge as content.
2. **Fill specific gaps.** Check public DNS. Select one same-origin content link
   before testing permission. Retrieve it only if allowed, without replacing a
   disallowed selection. Inspect one eligible advertised JSON API description,
   never its operations. No such description qualified in this run.
3. **Observe in Chromium.** Use a new offline context for each captured page.
   Compare paragraph fingerprints, inspect visible gate markers and count native
   [WebMCP registrations](https://developer.chrome.com/docs/ai/webmcp/imperative-api)
   with the experimental feature enabled. Keep [form declarations](https://developer.chrome.com/docs/ai/webmcp/declarative-api),
   script references and registrations distinct. A tool name is a clue, not permission.

First-wave browser replays ran offline. A separate guarded client fetched five files
from four sites. One library matched the SHA-256 fingerprint declared by 17 stores.
Sixteen replays used that verified copy, not a response from those stores.
Every rendered page lacked some resources or reported a script error; one attempted
navigation was stopped. Positive registrations are lower bounds. Missing tools,
visible barriers and text differences cannot establish ordinary browser behavior.

## Reviewed library test

Off by default. This is a bounded experiment, not general third-party browsing.
The original pilot has no unclaimed reader slots. Do not clear claims to repeat
it. Only use this mode on a reviewed, unclaimed prefix of the reader queue.

A private JSON file maps exact publisher origins to exact versioned script or
stylesheet URLs and independently reviewed hashes (SHA-256 hex or a single
SHA-256/384/512 integrity token). For example, the placeholder below deliberately
fails validation:

```json
{"https://www.example.org":{"https://cdnjs.cloudflare.com/ajax/libs/jquery/3.7.1/jquery.min.js":"REPLACE_WITH_REVIEWED_HASH"}}
```

```sh
.venv/bin/python scripts/pilot_pairs.py --finish --reader --enhanced --reviewed-assets /path/to/review.json
```

The [allowlist](../scripts/pilot_external_assets.py) covers selected libraries on
cdnjs and jsDelivr. A URL must also be declared in the page and requested by the
browser. Visits run one at a time. One auxiliary origin, its own crawler rules
and at most five files share **six extra requests across both browsers**. The
client sends no credentials or publisher referrer. No page redirects, linked
works, prefetching or extra slots. A denied or altered file stays unavailable.
[Local browser tests](../tests/test_pairs_integration.py) use mocked responses;
no external library bytes from this pilot were available for live validation.

## Rebuild the Atlas without private data

From the repository root, run `python3 scripts/build_atlas.py`, then open
[`docs/access-atlas.html`](access-atlas.html) locally. The self-contained page
uses [aggregate pilot counts](../validation/atlas-pilot.json) and the checked-in
validation records. `python3 scripts/build_atlas.py --check` verifies that the
HTML matches those inputs. No accounts, credentials or visits are needed.

## Reproduce with the private captures

Use `uv sync --extra browser --extra archive` and install Chromium with
`uv run --extra browser playwright install chromium`. Keep the pinned roster,
screening file, opt-outs, requests and browser results private. Run from the repo root.

**Refresh the reports from saved evidence, without a crawl:**

```sh
.venv/bin/python scripts/pilot_coverage.py --rebuild --publish-summary
.venv/bin/python scripts/pilot_update.py --publish-summary
python3 scripts/build_atlas.py
```

To rerun the browser checks, first build the panel above. With Chrome installed,
run these offline comparisons, then republish the aggregates and rebuild:

```sh
.venv/bin/python scripts/pilot_corroboration.py
.venv/bin/python scripts/pilot_corroboration.py --large
.venv/bin/python scripts/pilot_corroboration.py --logins
.venv/bin/python scripts/pilot_tool_replay.py
.venv/bin/python scripts/pilot_prose_replay.py
.venv/bin/python scripts/pilot_screen.py
.venv/bin/python scripts/pilot_update.py --publish-summary
python3 scripts/build_atlas.py
python3 scripts/build_atlas.py --check
```

The first two comparisons use matching saved HTML without cached page assets. Hidden
or ambiguous regions do not corroborate prose. The tool check uses only the
verified adapter where one was captured and repeats the test without it. Private
receipts preserve visit identifiers and aggregate observations, not paragraph
text, tool names or schemas. A new GET must be compared with its own response.

The private `data/validation/crux-indicators/panel.jsonl` keeps one record per
sampled domain. `profile` describes the site; `project.cells` holds all 37 checks;
`archive` preserves each capture date and observer. `archive_index` is diagnostic
only. `gaps` groups unresolved fields by the first missing input, not by permission
to retry. `panel-counts.json` contains the totals. The update publishes only
aggregates in `validation/chrome-update.md` and `validation/atlas-pilot.json`.
To refresh just the join, omit `--rebuild`.

`panel-v2.jsonl` adds `followup`, `public_dns` and `ever_measured`. The original
`coverage` and `gaps` stay tied to the first wave. A question answered on two dates
counts once; the two answers are kept separately. No archive answer fills a live gap.

Run `scripts/pilot_recovery.py` and `scripts/pilot_pairs.py` without flags to inspect
eligible counts offline. To see if collection is still running, use
`.venv/bin/python scripts/pilot_pairs.py --status`. This reads local records only.
The 479 follow-ups include repeat comparisons and are **not** 479 extra domains.
Live stages preserve earlier receipts:

- **Recovery:** `--through N` sets a cumulative limit. The first 25 checked four
  stale claims, eight missing records and 13 failed connections. Only 14 replied,
  below the threshold of 20. The remaining five connections get a single attempt
  after an independent 50-site batch demonstrates healthy transport. No refusals
  are retried.
- **Comparison:** `scripts/pilot_pairs.py --through N` used limits of 5, 25 and 50.
  Then `--remaining --through 100` starts the expansion: 417 unvisited addresses,
  seven redirects and those five interrupted connections. No repeat comparisons.
- **Continue:** `scripts/pilot_pairs.py --finish` requires at least 100 contiguous
  claims, checks the last 50 and refreshes the scorecard every 25 sites and at
  the end of the trial. Chromium restarts after at most six visits. Fewer
  than 40 HTTP replies, a 429, an interrupted claim or a processing error prevents
  the next batch. Add `--background` for a single local run; see `pairs/expansion.log`
  in the private data directory. No schedule or automatic restart.
  Add `--reader` after the 50-site trial to compare installed Chrome on
  unclaimed sites only. This does not raise the request budget.
- **DNS:** `scripts/pilot_dns.py --collect` checks missing public records only.

**Small-page check.** `scripts/pilot_reader_check.py` lists four older pages
without a previous browser follow-up. `--through 1`, then `--through 4` are
cumulative. Each check starts with fresh rules and one homepage. Both browsers
share up to six more requests, including a separate policy check for any static
sibling host. No linked page, redirects, sign-in or repeated attempts. A file
refusal stops that site's check. This is a targeted test, not an estimate
of browser coverage across the web. A separate recovery slot used fresh rules,
the same root URL and at most one pre-reviewed stylesheet after a 24-hour
cooldown. That slot has been used. Neither study is part of the earlier 133-site
reader sample.

For future unclaimed reader slots, `--finish --reader --enhanced` uses version 3
and prioritizes declared scripts in the same six-file budget. It never repeats
completed visits. The earlier reader comparison excludes this method.
`scripts/pilot_dns.py --gaps` permits one DNS-only recheck of a failed gateway
lookup after 24 hours. A failed retry cannot replace an earlier observation.

The December 20 run paused after five address lookups failed before sending
any web request. `scripts/pilot_pairs.py --repair-dns` covers only those five.
All five returned HTTP responses on December 22. Continuing required four
replies, no errors or rate limits, and the usual 40 replies in the last 50.
Separately, `scripts/pilot_dns.py --repair` covers four public-record lookups
that had failed completely, after at least 24 hours. Both commands preserve
the originals, skip existing claims and replace rather than add to the totals.

On December 22 a browser failure left four empty claims. The pacing log shows
one never reserved a request. The other three may have sent requests; wait at
least 24 hours from the last reservation window. Two later classification
failures and one paused browser check have valid page records but no browser
pair. Do not repeat those visits to improve the comparison count.

After expansion, run these scripts **without flags** for an offline plan.
Each live limit is cumulative. Run one at a time and review the responses before
continuing. Stop on a rate limit, server error, failed request or new interruption.
Each visit starts at the original address with fresh rules and at most four GETs.

| Script under `scripts/` | Live limit | Which sites |
| --- | --- | --- |
| `pilot_interrupted.py` | `--through 1`, then `--through 4` after cooldown | Four empty claims only |
| `pilot_redirect_recheck.py` | `--through 1`, then `--through 5` | Five older redirects; no guessed destinations |
| `pilot_redirect_recheck.py --locale` | `--through 1`, then 3 and 7 | Previously unseen destinations; allow only validated language queries on approved routes |
| `pilot_delays.py` | `--through 2` | Two pages deferred before sending a request; honor the site's full wait |
| `pilot_size_recheck.py` | `--through 1`, then 2 | Two reviewed size stops only; both slots already used |

Refresh with `.venv/bin/python scripts/pilot_update.py --publish-summary`.
Before starting the next round, freeze the published numbers once with
`.venv/bin/python scripts/pilot_progress.py --save "Round name"`. Refreshes
never overwrite the checkpoints. A different panel or changed definition
requires a new series; do not carry percentages between series.
The latest visit supplies the outcome. Earlier receipts remain separate; later
recoveries do not change who entered the browser comparisons.

| Step | Command | External traffic |
| --- | --- | --- |
| Rebuild the original panel | `.venv/bin/python scripts/crux_pilot.py` | None |
| Plan follow-ups | `.venv/bin/python scripts/pilot_followup.py` | None |
| Run cleared follow-ups | Same command with `--through 5`, then `25`, then `1000` after review | DNS and permitted GETs |
| Render saved pages | `.venv/bin/python scripts/render_pilot.py --include-work` | None |
| Inspect candidate assets | `.venv/bin/python scripts/pilot_assets.py` | None |
| Collect reviewed assets | Same command with `--through N` | Up to three files per site |
| Recheck with verified files | `.venv/bin/python scripts/pilot_assets.py --replay` | None |
| Rebuild the table | `.venv/bin/python scripts/pilot_matrix.py --publish-summary` | None |

Check receipts between stages. The live stages share a lock and use an identified
client, no credentials or retries, at least 2.75 seconds globally and 10 seconds per
site between web requests, plus longer declared delays. A `STOP` file in
`data/validation/crux-indicators/` pauses follow-ups. No automatic retries.

`matrix.jsonl` there keeps one row per domain, the measured host, time, outcomes
and any second page. Its 37 cells distinguish observed, no supported clue, partial,
not applicable, restricted, unknown, not attempted and error. Only the first two
count as measured. Do not average them into an openness score.

## Optional historical comparison

For missing pages or rules, we searched the [December archive](https://commoncrawl.org/blog/december-2026-crawl-archive-now-available)
using [Common Crawl's block index](https://commoncrawl.org/cdxj-index). We checked
the original HTTPS host, not an interchangeable bare or www variant. Of 549 selected
records, 535 supplied evidence, 13 were inconclusive and one failed verification.
This provided 374 rules results and 161 historical pages. Of those rules results,
274 covered domains without rules evidence from our visits.

Keep these dates and observers separate. The archived rules and page may even have
different capture dates. No live access, missing tool or reader experience is
inferred from an archive. The targeted block lookup is not an exhaustive history.

To reproduce, save the [pinned index](https://data.commoncrawl.org/cc-index/collections/CC-MAIN-2026-51/indexes/cluster.idx)
as `data/validation/crux-indicators/cc-2026-51.idx`. After building the matrix, run
`scripts/pilot_archive.py` with the project Python and `--blocks 760`, then
`--records 1000`, then no flags to summarize offline. Only the first two modes read
external data, exclusively from the archive. The reader verifies the index hash,
range, URL, HTTP status, capture time and payload digest. It stores reduced findings
in `history.jsonl` and counts in `history-counts.json`, never archived page bodies.

For the 220 domains with no measurement from either source, we repeated the same
lookup against the [November index](https://data.commoncrawl.org/cc-index/collections/CC-MAIN-2026-47/indexes/cluster.idx).
Use `cc-2026-47.idx` and add `--release CC-MAIN-2026-47` to each archive command
above. The 214 index lookups led to 46 records: 26 rules results, 12 pages and
eight inconclusive responses. The 38 useful records covered 30 additional sites.
Of the remaining 190, 42 had an indexed rules status but no verified answer:
21 refusals, 13 redirects and eight successful but unusable responses.
