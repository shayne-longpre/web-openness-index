# What does the work itself declare?

**December 16, 2026 · Ready for explicit JSON-LD declarations in the returned HTML.** Two publishers now supply live examples of **yes**: [niconico](readiness-subscription.md) and [Evolve University](https://evolve-university.com/video-subscription/). A missing declaration is not a no, and [a subscription can be free](https://schema.org/requiresSubscription).

## A missed declaration and a fresh check

A [2024 archive lead](../validation/subscription-transfer.json) predicted a subscription on an [Evolve library video](https://evolve-university.com/library/muay-thai/basics/video-jab-cross-combination/). The HTML confirmed it, but the scanner abstained. An unescaped line break in the description broke the JSON, and the page and video appeared in separate scripts.

We now escape raw line breaks or tabs **only in prose**. We accept a separate recording only when the page at the requested URL names that one recording exactly, allowing a site-name suffix. Duplicate keys, conflicting wrappers, other recordings and broken declarations stay inconclusive. The original page now passes on replay. A [different video](https://evolve-university.com/library/boxing/basics/video-jab-cross/) from another section matched on its first visit after the fix. These are two works from one publisher, not two independent publishers.

## A paywall is not a subscription declaration

Both New Scientist articles matched the expected paywall marker. Neither supplied the separate JSON-LD subscription property.

| Response | Publisher's label | Free-access flag | `requiresSubscription` |
| --- | --- | --- | --- |
| [Football simulation](https://www.newscientist.com/article/2208545-google-has-made-a-virtual-soccer-pitch-to-train-ais-to-play-football/) | Subscriber | False | Absent, despite our prediction of true |
| [Football tactics](https://www.newscientist.com/article/2422562-deepmind-and-liverpool-fc-develop-ai-to-advise-on-football-tactics/) | Everyone | True | Absent |
| [Earlier copy of the same tactics article](https://github.com/rocksun/mwblog/blob/acf85a2a669cf1e445766fd138c501c7089a8975/ai/2422562-deepmind-and-liverpool-fc-develop-ai-to-advise-on-football-tactics/2422562-deepmind-and-liverpool-fc-develop-ai-to-advise-on-football-tactics.origin.html) | Free; links to the subscriber article | True | Explicit false |

[We chose the pair](../validation/targets-access-holdout.json) using the archived article and its related-story card. We checked each page's own `articlePaywall` value independently of the scanner. The four new works across both publishers took eight requests: rules plus HTML per work. No browser, account, playback or quota test.

The [three complete archive replays](../validation/subscription-transfer.json) recovered false from a JSON boolean (New Scientist), a Schema.org identifier (Dailymotion) and a string (LinkedIn Learning). The Dailymotion archive is a **different video** from the [original mismatch](../validation/results-2026-11-29-work-subscription-direct.json). The original teaser response has no JSON-LD. The mismatch stands; we cannot say why different representations were served.

The [LinkedIn Learning course pair](../validation/subscription-course-pair.json) provides both booleans in archived lessons. Neither a paid offer nor a subscription on a related download counts as a declaration on the primary work.

Run `uv run pytest -q tests/test_subscription_transfer.py tests/test_subscription_course_pair.py` offline. Public examples retain only relevant fields; tests also check the saved full Evolve, New Scientist and Dailymotion responses when available. The archive hashes refer to the original files, not the excerpts. To repeat an archive replay, pass the corresponding `archives` entry as the manifest and the pinned HTML on stdin to [the replay script](../scripts/replay_archived_work.py).
