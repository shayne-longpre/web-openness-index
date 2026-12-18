# What a reuse declaration proves

**17 December 2026 · `crawler.reuse_declarations`.** Ready for two questions about a usable robots.txt: does it point to a license via an absolute HTTP(S) `License:` URL, and do both Cloudflare managed-section markers enclose a nonempty `Content-Signal:` line? Neither proves permission, enforcement, who chose the rule, or what the license says.

| Expected result | Sites | Examples |
| --- | ---: | --- |
| License pointer | 4 | Bustle links off-site; Medium's rules were usable despite a 403 homepage. |
| Managed section | 4 | Press Herald, eCode360, Central Maine and TV Tropes; two directive variants. |
| Other literal clues, still exploratory | 4 | Baltimore Sun and NY Daily News shared the same TDM tag. The Telegraph's 402 linked to two TollBit hosts, without a price. Launchpad used an older AI vocabulary. |
| No clue on the cited responses | 6 | LangChain and The Motley Fool had Content Signals without both markers. JoVE's challenged page was not counted. |
| Unable to assess | 3 | HRW returned 403 for the rules. Ask a Manager and GameSpot sent identical rules to eCode360 but also a challenge header. The scanner stopped. |

**20/21 before, 21/21 after the fix**, including three correct abstentions. Launchpad's `Content-Usage: ai=n` was lost. We now keep the [older `ai` key](https://www.ietf.org/archive/id/draft-ietf-aipref-vocab-01.html#section-6.1) distinct from [`train-ai`](https://www.ietf.org/archive/id/draft-ietf-aipref-vocab-09.html#section-6.1). No preference is resolved for a particular bot or path. Current vocabulary, other TDM values, typed RSL declarations and quoted crawler prices still need varied real positives.

## Reproduce offline

An automated reviewer inspected raw inputs from the [pilot](static-pilot.md#method) separately from predictions. These selected cases are regression checks, not a blind holdout, human adjudication or an accuracy estimate. The [panel](../validation/reuse-panel.json) records the expected value, number of cited responses, timestamps, statuses, selected headers, reduced excerpts and original body hashes. Each host identifies HTTPS `/robots.txt` then, if permitted, `/`. An empty object means no clue on the cited sources; null means no usable source.

```sh
uv run pytest -q tests/test_reuse_access.py tests/test_reuse_panel.py tests/test_static_access.py
```

The [scanner replay](../tests/test_reuse_panel.py) checks request order, outcomes, exact findings and citations. It uses minimal HTML around the public excerpts. With private pilot files installed it also verifies the original bodies and replays the retained responses; otherwise the full-body checks are explicitly skipped. Those are two views of the same 21 hosts, not 42 sites. No network, license fetch or payment is involved.
