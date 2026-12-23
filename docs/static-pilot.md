# What does one visit tell us?

**17 December 2026 · 250 selected domains · one diagnostic, not a survey.** The home page, an individual work, the rules for fetching it and the rights to reuse it can all differ. Report each separately. The sample cannot establish a web-wide rate or trend.

[Sample](../validation/static-pilot-frame.json) · [Results by domain](../validation/static-pilot-results.jsonl) · [Full inventory](signals.md)

December 22 reanalysis: 11 homepages and one linked page had ambiguous work
identities but no license or subscription declarations anywhere in the complete
markup. Those two fields now read “no evidence” instead of “error.” A separate
[article review](reader-benchmark.md) identified two more stories. The original
responses and first-review labels are unchanged.

## What the rules said at the homepage

Of 250 selected domains, 202 returned usable rules and five returned 404 or 410 (no rules file). The other 43 stay unknown: 38 inconclusive visits and five interrupted records. Apply each name’s rules, falling back to the wildcard group, then to no exclusion. **These are instructions, not observed blocks.** We made no requests as these bots.

| Purpose and names | Excluded at least one | Excluded all |
| --- | ---: | ---: |
| Web search · Googlebot, Bingbot | 3 / 207 (1%) | 0 / 207 |
| AI training · GPTBot, ClaudeBot | 91 / 207 (44%) | 65 / 207 |
| AI search · OAI-SearchBot, Claude-SearchBot, PerplexityBot | 61 / 207 (29%) | 24 / 207 |
| User-requested · ChatGPT-User, Claude-User, Perplexity-User | 56 / 207 (27%) | 21 / 207 |

Groups differ in size and overlap across sites. Only 110 files named any of the ten; 200 included a wildcard. Other common names include CCBot (87), Applebot-Extended (71) and Google-Extended (70). Of 19 files with recognized Content Signals, five contained a labeled Cloudflare policy section. Five files linked to a license.

## What the pages returned

- **127 complete HTML homepages.** Of the 207 sites above, six excluded our scanner. Among the other 201, 24 redirected, 19 hit the size limit, 11 had challenge or ambiguous markers and 20 had another status, format, delay or failure.
- **50 second pages selected, 47 usable.** Two returned 403 and one redirected. Of 47, 24 had substantial article prose (at least two paragraphs and 400 characters), two had shorter text, four had no counted paragraphs and 17 were unknown. These were candidates, not 47 verified articles. Two appeared to be indexes. Of 77 homepages with no selection, 38 exceeded the analysis or decoding limits.
- **Software routes.** Of the 127 homepages, 37 linked feeds, 34 had same-site interface clues and 11 advertised Markdown. Thirteen advertised an llms.txt guide, six an API catalog and three each a skills index or AI catalog. No declarative WebMCP form was detected; 33 pages could not be assessed by that parser and five gave partial results. Script-registered tools were not examined.
- **Delivery clues, not blocks.** Across each attempted homepage and its associated rules response, we found Cloudflare markers on 55 hosts, CloudFront on 40, Fastly on 32 and Akamai on nine. Providers can overlap and some markers weren't retained.

## Examples that changed our interpretation

- **Homepage and story rules can differ.** Phys.org excluded GPTBot and ClaudeBot from the selected news path but not from the root.
- **“Not free” doesn’t tell us how much text arrived.** The Baltimore Sun returned no counted article paragraphs and a subscription notice, Harvard Business Review returned 374 characters, and The Nation returned 11,973. None tells us how much a person could finish.
- **A header can be the only advertisement.** LangChain's documentation linked to a server card and an agent card in an HTTP header. The old parser missed both. The response also advertised a Markdown version, skills index, API catalog and two guides.
- **Being asked to pay can reveal a machine route.** The Telegraph returned 402. Its header advertised an MCP card, an agent manifest, two catalogs and guides. The page linked to [TollBit’s app and documentation](https://docs.tollbit.com/docs/other-access-methods), but provided no verified crawler price. We only record that clue on a 402 with both exact link hosts. [Agent manifests and AI catalogs](https://developers.googleblog.com/en/connecting-the-agentic-web-with-ard-and-ai-catalog/) also appeared on successful responses.
- **Shared defaults can look like independent decisions.** GameSpot, Ask a Manager and eCode360 returned identical rules with a labeled Cloudflare section. The first two also sent an explicit challenge header. We did not use those responses as permission.

## Four additions to the existing questions

| Question | Static evidence | What remains unknown |
| --- | --- | --- |
| Can I finish reading? | Article paragraph count and length, free-access declaration and access notices, side by side. | Whether text is complete or visible, or a reader has exhausted a meter. |
| Can a machine reuse this? | AI preferences, text-mining reservations, license pointers and an explicit USD crawler quote on a 402 response. | Legal permission, the terms behind a link, actual price paid or enforcement. |
| Does the site help an assistant? | Links to guides, skills, tool descriptions, alternative formats and sign-in information; forms explicitly labeled for agents. | Links may be examples elsewhere. A form may still require a person. Scripts can add tools after load. |
| What does the API advertise? | Methods by declared security in a verified JSON description. | Which calls will succeed, be charged for or change state. No operation was invoked. |

The [20 release checks](mvp-review.md) keep their tested scopes. The [four additions](readiness-technical.md) have narrower validated claims than the table above. The [reader](reader-benchmark.md), [reuse](readiness-reuse.md) and [agent](readiness-agent-static.md) checks replay retained responses; these are not blind accuracy estimates. The replay now recognizes direct guide links, skills indexes and a legacy Content-Usage value at Launchpad.

## What else deserves attention?

We reviewed all 96 pre-existing fields outside the release set (including two compatibility copies). Four already validated details deserve a more visible place **within** the eight questions: an explicit work license, requested crawl delays, sitemap announcements and an advertised OpenSearch description. Each answers a narrower question than “is this site open?”

- **Readers.** Distinguish authentication from a sign-in link, and a declared non-free work from a meter. [Apple](https://support.apple.com/en-us/119829) also uses a page's free-access declaration when deciding what to use as AI context. A private browser session, quota or subscription is not observable here.
- **Search and training.** Preserve the ten-name panel and record named vs default rules. Also keep [Common Crawl](https://www.commoncrawl.org/ccbot) (a public corpus), [DuckAssistBot](https://duckduckgo.com/duckduckgo-help-pages/results/duckassistbot) (answer retrieval), [Amazon's three purposes](https://developer.amazon.com/docs/amazonbot/amazonbot) and Applebot separate. The additional names are only shown where explicitly listed. [Google-Extended](https://developers.google.com/crawling/docs/google-extended) and Applebot-Extended are use controls, not visits. An allowed path is not a reuse grant. [Private Search Console settings](https://developers.google.com/search/docs/fundamentals/gen-ai-controls) aren't visible to a public crawl.
- **Previews and reuse.** Keep [passage exclusions](https://developers.google.com/search/docs/crawling-indexing/robots-meta-tag) separate from page-wide rules. Record [Content Signals](https://developers.cloudflare.com/bots/additional-configurations/managed-robots-txt/) separately from draft [Content-Usage](https://www.ietf.org/archive/id/draft-ietf-aipref-attach-05.html) ([vocabulary](https://www.ietf.org/archive/id/draft-ietf-aipref-vocab-09.html)), [TDM](https://www.w3.org/community/reports/tdmrep/CG-FINAL-tdmrep-20240510/), [RSL](https://rslstandard.org/rsl) and [crawler prices](https://developers.cloudflare.com/ai-crawl-control/features/pay-per-crawl/use-pay-per-crawl-as-site-owner/advanced-configuration/). Values are literal, not a precedence or legal analysis. Treat policy text as a [lead for review](policy-release.md). A Cloudflare template label requires an actual directive between its start and end markers.
- **Agents and hybrid access.** Look for explicit [WebMCP forms](https://developer.chrome.com/docs/ai/webmcp/declarative-api), not every form. [Tools registered by scripts](https://developer.chrome.com/docs/ai/webmcp/imperative-api) need a controlled browser. An advertised [Markdown alternate](https://developers.cloudflare.com/fundamentals/reference/markdown-for-agents/) is not a successful format negotiation. Sign-in hints such as [OAuth resource metadata](https://www.rfc-editor.org/rfc/rfc9728.html) are not proof a user can obtain access.
- **Tools.** [Mintlify](https://www.mintlify.com/library/how-to-give-ai-coding-assistants-access-to-your-docs) advertises tool cards in headers. Its format differs from the [experimental MCP server card](https://github.com/modelcontextprotocol/ext-server-card), which deliberately omits tools. Do not turn either into a universal capability count. [Live MCP discovery](https://modelcontextprotocol.io/specification/2026-07-28/basic/versioning) and an authenticated tool list need a separate, operator-controlled test. Even [tool annotations](https://modelcontextprotocol.io/specification/2026-07-28/server/tools) are not guarantees. When a selected JSON response is an [A2A card](https://a2a-protocol.org/latest/specification/), we can count advertised skills and security schemes. [One public example](https://agent.tonywood.org/.well-known/agent-card.json) declares seven skills; [another](https://github.com/NovaLux12/agent-card/blob/main/agent-card.json) declares four. Neither was invoked. For [OpenAPI](https://spec.openapis.org/oas/v3.2.0.html), an operation can clear inherited security, allow an anonymous alternative or say nothing. These are different.
- **Context.** HTTP errors by request type, DNS, TLS, provider and cookie markers help explain results. They are not scores or attribution of a block. [Signed bot requests](https://datatracker.ietf.org/doc/draft-ietf-webbotauth-httpsig-protocol/) identify clients; an ordinary page cannot establish whether a site accepts them. Archive coverage and cache behavior are separate optional checks.

## Method

- **Frame.** Freeze one host per registrable domain. 200 came from the [catalog](site-catalog.md): service-labeled hosts with a parent in Tranco PY4VJ’s top 100,000. We reviewed 223 candidates and left out 23 before collection. The other 50 were chosen to look for developer tools. Old service labels are sampling aids, not verified current sectors. The sample favors publishers and documentation sites.
- **Visit.** A named research client requested HTTPS robots.txt, then the permitted root, then at most one same-origin candidate. First eligible permalink, then article heading, then story-like path, in document order within a tier. Exclude risky links and respect nofollow. A candidate can be a listing or video. Stop on refusal, challenge, unclear rules or opt-out. No redirects, retries, credentials, scripts, media, tool calls or payments. Cap each response at 1.5 MB. Above 500,000 characters, don't select a follow-up or estimate article length.
- **Pace.** The initial stage allowed four concurrent domains, 6 seconds between requests to one site and 1.2 seconds globally. After the first two 429s we stopped, reviewed the logs and resumed on untouched sites at three concurrent domains, 10 seconds per site and 2.5 seconds globally. Honor longer crawl delays or defer. Each 429 pauses dispatch for at least a minute within a run; a second stops the run. Three sites returned 429. Of 245 saved visits, 240 received an HTTP response. We can account for 490 dispatches and 485 HTTP statuses; five interrupted slots have no reliable dispatch history and were not retried.
- **Replay.** [Collection](../scripts/static_pilot.py) and [analysis](../scripts/replay_static_pilot.py) are separate. Replaying saved responses makes no network calls. It checks the hashes of retained text and repeats link selection. The public result contains no article text, raw links, cookie names or authorization headers. The live sample did not collect browser content, cards, API descriptions or authentication challenge strings. Those checks use separate controls. The [tests](../tests/test_static_replay.py) include reduced real examples. With the private captures present, `uv run python scripts/replay_static_pilot.py` rebuilds the results offline. `uv run pytest -q tests/test_static_replay.py` checks them.
- **Read a row.** Statuses are in order: rules, home, candidate. Null denotes no HTTP status, not necessarily a dispatch. Missing fields were not assessed. A missing rules file (404/410) is different from a failed check. Exclusions are policy results, not observed treatment. “Named” is an explicit group, not necessarily a restriction. Provider clues combine rules and page responses; this pilot saved only a subset of headers. No clue does not mean no provider.

**New shortlist, not new visits:** the [seeded selector](study.md) found 228 links on 80 of 127 homepages, up from 50 with the original procedure. Forty-six had no candidates and one couldn't be assessed. The original 50 follow-ups remain unchanged. Check shortlisted URLs before freezing one per publisher. Keep an explicit homepage-only stratum for services. When repeating, freeze URLs, bot groups and parser versions; compare the same page under the same conditions and report attrition.
