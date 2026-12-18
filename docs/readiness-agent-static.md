# What sites advertise to software

**17 December 2026 · 22 sites, 22 expected results, no new traffic.** Two questions are ready within the bounds below. A link is not a working service, and published sign-in rules do not tell us who gets through.

| Question | Checked on saved responses | Boundary |
| --- | --- | --- |
| Which machine links does this page advertise? | 13 pages with links, 3 complete negatives, 2 unavailable. | Count each kind once across the HTTP Link header and static HTML. No service, script or tool was run. |
| Which requests does this API describe? | Two OpenAPI 3.1 JSON files, 149 inline operations. Two other pages correctly yielded no count. | Count by HTTP method family and declared security. Not an inventory of every API on the site. |

## Examples

- LangChain advertised seven kinds of link, including separate agent and MCP cards. Postman advertised a guide and Markdown; a link **about** API catalogs did not count. Checking ordinary links caught Netlify's guide and checking a second skills path caught Stripe's skills index.
- Stripe and Vercel exceeded the HTML inspection limit. The Telegraph returned HTTP 402 but advertised seven routes in headers. Keep these three positive results **partial**; never treat an unobserved route as absent. NPR exceeded the limit without a positive; Etsy returned 403. Neither is a negative.
- Ask the Earth: 25 GETs inherited the document's security requirement; two explicitly cleared it. Vike: 114 GETs and eight POSTs inherited a choice of two schemes. Count operations, not alternatives or paths. Open Domain Data's linked description returned 404. Flow Data showed examples in code blocks, not a link.
- **Still exploratory:** WebMCP forms, A2A skill details, commerce profiles, authentication challenges, other API dialects and rare security cases such as anonymous alternatives. Operator examples and constructed edge cases test the code but do not establish field reliability. No references or API operations are followed.

## Reproduce offline

An automated reviewer inspected saved Link headers, HTML tags (using a separate HTML parser) and JSON paths, not scan outputs. This is a selected regression panel, not a blind accuracy estimate or human adjudication. [Labels](../validation/labels-agent-static.json) · [Inputs and capture hashes](../validation/inputs-agent-static.json) · [Results](../validation/results-2026-12-17-agent-static.json).

```sh
uv run pytest -q tests/test_agent_replay.py tests/test_agent_access.py tests/test_agent_card.py tests/test_openapi_operations.py
```

The [replay](../tests/test_agent_replay.py) checks exact GET order, cited URLs, outcomes and values. Public reductions replace body text, robots rules, API paths and scheme names; padding recreates the parsing limit. With private captures in `data/validation/` it also checks the saved file and cited body hashes, then replays the original response text and relevant headers. Otherwise those tests skip explicitly. Both runs represent the same sites.
