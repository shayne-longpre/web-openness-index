# Which machine interfaces does a page link to?

**16 December 2026.** Three signals are ready for **link discovery only**. A destination can describe a tool, show an example, or point to another site. We did not sign in, call tools or test whether any listed service works.

| Exact destinations on 14 saved pages | With links | Without | What counts |
| --- | ---: | ---: | --- |
| MCP-related links | 4 | 10 | Named hosts, paths or descriptors, not a mention in prose |
| Agent-card links | 3 | 11 | Named card paths, including the older well-known agent.json |
| All candidate machine links | 10 | 4 | Recognized HTML links and HTTP service relations, including API discovery |

**Seven original visits.** [The recorded requests](../validation/live-machine-followup.json) include seven complete HTML pages from two small pilots. On Tony Wood and Socionet, three of four MCP and agent-card lists matched the pre-visit labels. Socionet also linked to a [BuiltWith example](https://socionet.cz/en/for-ai-agents/). The scanner correctly found this fourth MCP link; it should not count toward Socionet’s three same-site links. We kept the initial disagreement.

The other labels came from inspecting saved source, not a blind trial. Two original collector misses remain visible: only two of five Kasada header links were recognized, and Climate & Capital Media’s [WordPress REST relation](https://developer.wordpress.org/rest-api/using-the-rest-api/discovery/) was missed. The updated scanner recovers both. It also ignores canonical and preload hints, avoids counting repeated navigation toward the link cap, and treats an incomplete header as inconclusive when no other evidence is available.

**Replay.** All [42 revised destination sets](../validation/results-2026-12-16-machine-followup.json) matched the [reviewed labels](../validation/labels-machine-followup.json) on both the hash-checked full responses and [short public excerpts](../validation/inputs-machine-followup.json). The counts above are selected tests, not estimates of adoption. The combined set overlaps the other two. Comparisons count unique URLs; the scanner retains separate sources and relations. A link’s `same_site` flag compares registrable domains with the final page, not with its HTML base address. It cannot establish ownership.

Run `uv run pytest -q tests/test_machine_followup.py tests/test_machine_discovery.py` offline. The scanner sees the page and its rules only; no advertised service receives a request. Tests always replay the public cases and also check full saved responses when available. The original SHA-256 digests refer to those full pages, not the excerpts.
