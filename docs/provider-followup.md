# Which network left a trace?

**16 December 2026.** We replayed the saved `robots.txt` headers from 16 hosts, not their pages. [All 32 comparisons matched](../validation/results-2026-12-16-provider-followup.json). This is a regression test on selected examples, not an estimate of detection accuracy. It made no live requests.

| Question | Result | What remains unknown |
| --- | --- | --- |
| Did a supported delivery network leave a response marker? | **Ready for four marker families.** 16/16: Cloudflare on six hosts, CloudFront on three, Fastly on three, Akamai on two. One response had two providers and three had no supported marker. | Which network delivered every page, whether a firewall ran, and what a different visitor would see. |
| Did we see a bot-control cookie name? | **Ready for four families.** The original 16 responses included Cloudflare on four, DataDome and HUMAN on one each, and ten without a supported name. [Four published responses](../validation/cookie-transfer.json) supply Akamai examples. | A supported name does not explain a denial. The same names occurred on both 200 and 403. |
| Did a response request a challenge? | **Ready for literal Cloudflare and AWS markers.** [Operator examples and ordinary controls](challenge-controls.md) include AWS Challenge and CAPTCHA. | The ordinary AWS comparison covers that provider only. We did not exercise any challenge. |
| Is there a possible TollBit gateway? | **Ready for DNS clues.** [Ten current DNS comparisons](../validation/gateway-transfer.json) include two named delegations, three corroborated generic delegations and five without gateway evidence. | We did not check uptime, prices, enforcement or whether the operator still serves content. |

## Cookie names, not cookie policies

[Zara](https://github.com/orgs/micropython/discussions/10946), [Mr Porter](https://stackoverflow.com/questions/60556310/running-curl-locally-returns-200-running-on-heroku-results-in-403) and [BDO](https://bugzilla.mozilla.org/show_bug.cgi?id=1796100) had published HTTP responses with both `_abck` and `bm_sz`. We replayed the relevant names, not values, on the recorded statuses (200, 200, 403, 302). These are third-party historical captures, **not** fresh visits. A capped list with no recognized name now yields unknown.

[British Airways](https://www.britishairways.com/content/information/legal/cookies), [Qatar Airways](https://www.qatarairways.com/en-jp/legal/cookie-policy.html) and [Mayo Clinic](https://www.mayoclinic.org/about-this-site/privacy-policy/cookie-list) describe Akamai cookies. Their three new rules-file responses carried no supported bot cookie. The first did not establish permission for our selected page; the others returned 403. We stopped there. These are three negative **responses**, not negative sites. Our hoped-for page comparisons were unavailable.

## A domain check is not a purchase

The [setup guide](https://docs.tollbit.com/docs/verifying-a-property) documents both nameservers and a domain verification record. Newsweek and TIME returned the named servers. TED, Invezz and Rolling Stone delegated to generic servers but also published the verification marker. The collector checks at most two TXT locations, only to corroborate a generic alias or delegation. It discards verification values. A bare address or verification record alone does not count.

The [directory](https://tollbit.com/demand/) suggested seven candidates. Four showed corroborating DNS, but **AP, Food Network and G2 did not**. AP published the verification marker alone. The prior Rolling Stone example supplied the fifth positive. Python and Simon Willison were controls. The scanner matched direct DNS inspection on all ten, not all directory predictions. Six inspections preceded the scan and four followed it. [November’s answers](../validation/tollbit-dns-2026-11-29.json) did not include TXT and remain conventional-only or absent on replay.

## Delivery markers

The old detector matched 14/16 delivery labels. Nature and Springer both put an internal cache before two [Fastly-shaped nodes](https://www.fastly.com/documentation/reference/http/http-headers/X-Served-By/). We now check the last node in [response order](https://www.fastly.com/documentation/guides/concepts/shielding/) plus the Varnish hop. A Varnish header alone, as on Reddit, is insufficient. Fingerprint's demo returned both a CloudFront request ID and a Cloudflare marker on a 404. We retain both.

**Repeat offline:** `uv run pytest -q tests/test_provider_followup.py tests/test_provider_signals.py tests/test_dns_metadata_probe.py`. The [reviewed examples](../validation/labels-2026-12-16-provider-followup.json) preserve only relevant markers. When available, original private header sets and cookie names must produce the same results. No cookies are sent; no gateway is contacted.
