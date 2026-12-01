"""Published Ghost branches and a short free article with a paid postscript."""

import pytest

from web_openness.probes.page_signals import PageSignalsHTMLParser


@pytest.mark.parametrize(
    ("html", "paid"),
    [
        # The only copied markup here is the meaningful subset of the operator's
        # default content-cta.hbs. See docs/operator-evidence-followup.md.
        (
            '<aside class="gh-post-upgrade-cta"><h2>This post is for paying subscribers only'
            "</h2></aside>",
            True,
        ),
        (
            '<aside class="gh-post-upgrade-cta"><h2>This post is for subscribers only</h2></aside>',
            False,
        ),
        ("<article><p>A public post.</p></article>", False),
        # A story can be exactly its summary, and still be a complete, free story.
        # Test a synthetic postscript, not any publisher's HTML or article text.
        (
            '<meta property="og:description" content="The school opens Tuesday.">'
            '<body class="single-post"><main><div class="entry-content wp-block-post-content">'
            '<p>The school opens Tuesday.</p><div class="passport-marketing-page">'
            '<div class="wp-block-passport-restricted-content">'
            '<div class="wp-block-passport-logged-out-view"><p>Subscribe for full access.</p>'
            '<p>$15 / month</p><a class="wp-block-passport-plan__button" href="/plans">'
            "Subscribe</a></div></div></div></div></main></body>",
            False,
        ),
    ],
    ids=["ghost-paid", "ghost-free-members", "public", "short-free-story-with-promotion"],
)
def test_subscription_wording_is_not_a_payment_requirement(html: str, paid: bool) -> None:
    parser = PageSignalsHTMLParser()
    parser.feed(html)
    parser.close()
    marker = bool(
        parser.markers["paywall"]
        or parser.paid_notice
        or parser.purchase_notice.found
        or parser.meter_notice.found
    )
    assert marker == paid
