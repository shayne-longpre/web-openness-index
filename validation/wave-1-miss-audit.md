# Why did 691 domains lack a complete homepage?

Offline review of the first 1,000 domains **after the 443 redirect checks, before further recovery**.
The 309 complete pages are outside this audit. A missing page is not a finding about openness.

| Last outcome | All misses | Reviewed | What to do |
| --- | ---: | ---: | --- |
| Archive-only hold | 36 | 2 | Keep offline. |
| Address check stopped the request | 175 | 8 | Separate DNS failure from unsafe addresses in future receipts. |
| Connection, read or protocol failure | 101 | 6 | Record the phase; only reconsider transient failures. |
| Rules redirected | 128 | 8 | Check destination and site boundary before following. |
| Homepage redirected | 74 | 8 | Check permission for the actual landing path. |
| HTTP error or possible challenge | 127 | 8 | Keep the response status and stage; do not bypass. |
| Rules excluded the homepage | 18 | 2 | Stop. |
| Unrecognized rules response | 17 | 4 | Distinguish text in an unusual format from HTML or JSON. |
| Partial, deferred or unusable homepage | 15 | 4 | Separate byte caps, waits and missing content. |
| **Total** | **691** | **50** | |

**What can be recovered?** Across all 202 terminal redirects, 20 receipts retain a permitted
URL shape, all homepage paths after a move to `www` (for example, `www.nvidia.com/en-us/`).
That is a lead, not permission or a promised success. The other 182 do not retain an
approved destination; we cannot tell why from a status code alone. Eleven other domains
hit the 1.5 MB HTML cap, three were deferred for delays of 20, 60 and 600 seconds, and
one returned no usable page content. Of the 175 address failures, 101 had prior infrastructure
labels and just 14 were likely public sites; the labels are not proof of a cause.

## Receipt checks

Each name below is one sampled domain. Identical findings are grouped. “Rules” means
`/robots.txt`; “home” means the requested page, not necessarily an article. No new visits.

| Sampled domains or hold IDs | Evidence from the last visit |
| --- | --- |
| `0975c206c46c`, `14ffd5ac029a` | Archive-only; no request. IDs are sample hash prefixes. |
| tdnsv6.com, footprintdns.com, ttdns2.com, svc.ms, t-msedge.net, ggpht.com, gtld-servers.net | Address safety error before dispatch; all seven previously labeled infrastructure. |
| shinigami.asia | Same pre-dispatch error, but labeled as a likely public site. No specific DNS cause saved. |
| samsungapps.com, epimg.net, confirmtkt.com | Connection timed out before any rules response. |
| wakuhyfeserucu.com, repec.org, msftstatic.com | Connection error fetching rules; no HTTP status or narrower cause saved. |
| digitaloceanspaces.com | Rules 302 on a shared service; no follow-up. Do not infer a common tenant policy. |
| scif.com, npmjs.org, premierleague.com, totvs.com.br, nianticlabs.com, megafon.ru | Rules 301 on both attempts; no approved destination retained. |
| dome9.com | Rules 302 on both attempts; no approved destination retained. |
| proservice.ge, eufylife.com, gitlab.com, google-analytics.com | Rules 200, home 301 on both attempts; no approved destination retained. |
| labfacil.com | Rules 200, home 302 on both attempts; no approved destination retained. |
| trendmicro.com, google.as, google.mu | Rules 301 to `www`, then rules 200 and home 301 there; last destination unknown. |
| ueiwsp.com | Rules 403; response title identified an edge IP restriction, not a robots instruction. |
| run.app | Rules 404, home 404; no root page at this shared address. |
| chinatimes.com, clever.com, tshaonline.org | Home 403 with challenge header; first two on `www`. |
| emp.de, fortunebusinessinsights.com | Rules 403 with challenge header; first on `www`. |
| 550909.com | Rules 403 with an error page; no confirmed challenge or robots rule. |
| pinterest.com | `www` rules: wildcard disallows the root. No homepage request. |
| ziprecruiter.com | `www` rules: wildcard disallows the root; the exception for `/llms.txt` does not apply. |
| playrix.com, 20wickets.com, cloudflareinsights.com | Rules 200 returned HTML naming Playrix, Exchange and Cloudflare Web Analytics respectively, not rules. |
| sevillafc.es | Rules 200 with nonstandard `application/text`; wildcard allows the root but excludes several paths. Test this format separately. |
| poynter.org, royaleapi.com | Rules 200, homepage deferred, not dispatched. Recorded delays were 600 and 60 seconds respectively. |
| globo.com | `www` returned home 200 with a news title but truncated HTML; count as partial. |
| ahacdn.me | Rules 404, home 200 labeled HTML, no saved body text. Status alone is insufficient. |

## Reproduce the draw

Join by sampled host. Exclude any host with a complete HTML result in either pass. Use the
last recovery observation where present, otherwise the first visit. Group by terminal
outcome above, separating rules from home redirects. Within each group take the indicated
number of lowest SHA-256 values of UTF-8 `wave-1-miss-v1:<host>` (lowercase, no newline).
The quotas oversample rare cases: use the full counts, not sample fractions, for prevalence.
None of the 16 sampled redirects retained a final approved URL, which is why the check
above also covers all 202. Review used local compressed receipts, not independent live labels.

| Local input | SHA-256 |
| --- | --- |
| `data/validation/wave-1/results.jsonl` | `7570090d1d750af1b5485f36d7327ca64a1b9584911446936e4794bae317bfa6` |
| `data/validation/wave-1-redirects/recovered.jsonl` | `87f4f24ca5b36bd90c5020b30a3bedb3370f9aa01615a6381fee7d5759446bf0` |
| `data/catalogs/wave-1-reviewed.json` | `d9f99778de32513a71e1b2351913e44e4da88bf5eda3ce5967ad1bcddcd552e4` |
