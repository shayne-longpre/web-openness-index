# Five more Ready fields — 29 November 2026

**26 of 113 fields are Ready; 51 have matching real-site comparisons.** Four new Ready fields read what a page declares. The fifth records its first DNS alias. None proves that a service works, grants access, or blocks a bot.

| Ready field | What a result means |
| --- | --- |
| `metadata.generator` | First nonempty generator meta value in the selected HTML, whitespace normalized and bounded. The site names the software; we do not verify it. |
| `metadata.json_ld` | A script tag declares the JSON-LD media type, even if its contents are empty or invalid. JSON validity and object types are separate. |
| `metadata.web_manifest_url` | First usable HTTP(S) target among up to 50 manifest links, resolved against the page URL and its first base declaration. We do not fetch the manifest. |
| `metadata.opensearch_url` | Same URL rule, but the link must declare both the search relation and the OpenSearch description media type. A human search page is not enough. |
| `network.dns_canonical_name` | First CNAME returned for the scanned hostname, not the last hop, origin server, or hosting provider. A failed lookup is unknown, not “no alias.” |

HTML scope is static source, not a rendered browser DOM. Template contents, foreign SVG/MathML subtrees and scripting-enabled fallback text are excluded. A truncated page can establish a visible generator or script marker but not their absence or a final resolved link. Unusable link targets are inconclusive; a policy stop is not a negative.

## Which websites, and why?

| Saved page | Independently inspected declarations |
| --- | --- |
| Python.org | JSON-LD; none of the other three. |
| Python documentation | Relative OpenSearch link alongside an ordinary search page. |
| Mozilla MDN | Manifest and OpenSearch links; no generator or JSON-LD. |
| JSON Feed | Hugo generator; none of the other three. |
| Imperva | WordPress generator, JSON-LD and two identical manifest links. |
| Sucuri documentation | JSON-LD only. |
| Example Domain | None of the four. |

[28/28 HTML comparisons](../validation/results-2026-11-29-html.json) matched [labels read from the source markup](../validation/labels-2026-11-29-html.json). Seven complete November 28 captures were hash-checked and replayed through the scanner; no links were followed. Each field has positives and negatives on at least two independent sites. Local HTTP additionally tests compressed HTML, relative URLs and exact request counts.

[12/12 DNS comparisons](../validation/results-2026-11-29-dns.json) matched saved live scanner output: Python and MDN had different Fastly aliases; Example Domain and Simon Willison had none. [Separate DNS lookups](../validation/labels-2026-11-29-dns.json) also checked the nameserver lists and three operators (Cloudflare, Route 53, Akamai). Nameserver/operator fields still need broader coverage. In particular, MDN's alias and DNS operator name different companies.

## What changed for providers?

[30/30 HTTP marker comparisons](../validation/results-2026-11-29-providers.json) matched across ten saved sites, including two Fastly positives and an F5 load-balancer positive. [Four DNS cases](../validation/tollbit-dns-2026-11-29.json) cover TollBit's conventional hostname; even its published examples did not expose a provider-named DNS record. See [the provider matrix](provider-coverage.md) for each product, evidence and next missing case.

**New traffic: 18 DNS queries, zero HTTP requests to measurement subjects.** Twelve DNS queries checked four TollBit hostnames; six checked aliases and nameservers. Public documentation was consulted separately. These small, overlapping samples test extraction, not provider market share or detection accuracy. Labels were read independently of predictions, not by a second annotator.
