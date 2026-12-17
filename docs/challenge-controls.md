# Did this response ask for a security check?

**16 December 2026.** Two documented signatures: [Cloudflare’s challenge header](https://developers.cloudflare.com/cloudflare-challenges/challenge-types/challenge-pages/detect-response/) and [AWS WAF’s action plus status](https://docs.aws.amazon.com/waf/latest/developerguide/waf-captcha-and-challenge-actions.html) (Challenge 202 or CAPTCHA 405). We inspect the final responses for the rules file and selected page. A 403 alone is not a challenge. No marker does not mean unrestricted access.

| Evidence | Offline result |
| --- | --- |
| [ScrapingCourse](../validation/results-2026-11-29-challenge-pair.json) and [three publisher controls](../validation/results-2026-11-30-challenge-controls.json) | 5/5 saved comparisons: one Cloudflare challenge and four ordinary responses. Two ordinary pages came from one publisher. |
| [GitLab incident](https://gitlab.com/gitlab-com/gl-infra/production/-/work_items/21683) and [NexaForge test zone](https://igprod.net/cloudflare-403-forbidden) | 2/2 published Cloudflare positives. GitLab reproduced the failure and corrected the rule. The test operator distinguished three different causes of a 403. |
| [Classmethod’s AWS deployment](https://dev.classmethod.jp/articles/aws-waf-what-is-challenge-action/) | 202 Challenge and an ordinary browser 200 on the same path. Both match for AWS; see the control’s limit below. |
| [WafCharm and AWS](provider-coverage.md#aws-captcha-one-published-response-not-a-complete-pair) | Both published positives, Challenge and CAPTCHA, matched over local HTTP. The AWS CAPTCHA walkthrough’s ordinary headers remain hidden. |

**How we checked the ordinary AWS response.** The operator’s [full-size screenshot](https://devio2023-media.developers.io/wp-content/uploads/2023/06/waf-challenge-access-200-response-header.png) identifies Firefox 113.0 and shows the end of the unfiltered response list. `x-amz-server-side-encryption` and `X-Cache` are adjacent. [Firefox 113 sorts these names case-insensitively](https://github.com/mozilla-firefox/firefox/blob/FIREFOX_113_0_RELEASE/devtools/client/netmonitor/src/utils/headers-provider.js#L73-L79), so an `x-amzn-waf-action` row would fall between them. This is an inference about one field, not a full header dump. The 200 also excludes both documented AWS action/status pairs, regardless of any hidden headers. We did not count this as a Cloudflare negative or evidence that the rule was off.

**Why it matters.** A 200 or 202 may contain a challenge instead of the article. We retain the HTTP status and marker, skip page-derived labels and avoid a second browser or cache visit. A challenged rules file cannot authorize further requests, even with a 404. Conflicting recognized actions yield no single verdict.

[Sanitized operator inputs](../validation/challenge-operators.json) · [Offline tests](../tests/test_challenge_controls.py). These are selected examples, not a population estimate. No test deployment was contacted.
