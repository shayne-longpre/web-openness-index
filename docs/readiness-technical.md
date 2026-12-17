# Seven technical questions ready for the first study

16 December 2026. Each row describes one observable fact. None tests what another visitor would receive.

| Ready field | What we can report | Evidence and boundary |
| --- | --- | --- |
| `crawler.purpose_policies` | Names excluded at this path out of 2 web search, 2 AI training, 3 AI search and 3 user-requested names. | [12 rule files](../validation/access-panel.json) and [fresh path checks](../validation/results-2026-12-16-release-check.json). A missing file imposes no rule. A denied request leaves the answer unknown. |
| `crawler.content_signals` | Literal search, answer-time input, training and reuse values anywhere in the file. | [Saved declarations](../validation/crawler-followup.json). We keep contradictions and unknown values. We do not assign these file-wide observations to individual agents. |
| `crawler.page_directives` | Recognized indexing, link and preview instructions by audience on complete HTML. | Six pages with instructions and two without. One truncated page is unknown. Live positives are meta tags. Repeated headers, dates and the nonstandard NoAI labels are tested [locally](../tests/test_http_local.py), not validated as effective opt-outs. |
| `agent.mcp` | Links with an MCP-related host, path or descriptor. | [4 positive and 10 control pages](machine-followup.md). A third-party example is a link, not a service owned by the publisher. |
| `agent.agent_card` | Links to current or legacy agent descriptions. | [3 positive and 11 control pages](machine-followup.md). The linked agent has not been called. |
| `agent.interface_links` | Advertised tool, API or sign-in links from HTML and response headers. | [10 positive and 4 control pages](machine-followup.md). Records include where the link was found and whether it shares the page’s registrable domain. |
| `infrastructure.cdn` | Cloudflare, CloudFront, Akamai or Fastly header clues on received responses. | [16 sites](provider-followup.md), including multiple networks and no supported marker. Not evidence of a firewall or challenge. |

The [draft training preference](https://datatracker.ietf.org/doc/html/draft-kelley-aipref-training-preference-signal) uses a name in the rules file, not a new crawler. Like Google-Extended, an explicit `__usage_ai-training` group appears in the named path decisions, never in the ten-name denominator. Google also distinguishes [training, grounding and search](https://developers.google.com/search/docs/fundamentals/gen-ai-controls). A search crawler’s name alone cannot settle those uses.
