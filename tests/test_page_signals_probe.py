import json
from datetime import UTC, datetime

import pytest

from web_openness.client import FetchResult, SiteClient
from web_openness.config import ScanConfig
from web_openness.models import Confidence, Evidence, ObservationOutcome, RequestRecord
from web_openness.probes.base import ProbeContext
from web_openness.probes.page_signals import PageSignalsProbe


@pytest.mark.parametrize(
    ("notice", "marker"),
    [
        ("<p>Subscribe to continue reading.</p>", "text:subscription-notice"),
        (
            '<div class="gh-post-upgrade-cta">'
            "<h2>This post is for paying subscribers only.</h2></div>",
            "text:subscription-notice",
        ),
        ("<p>Pay $2 to continue reading.</p>", "text:single-purchase-notice"),
    ],
)
async def test_amp_conditional_notices_preserve_markup_but_do_not_prove_a_gate(
    notice: str, marker: str
) -> None:
    conditional = (
        '<section subscriptions-section="content-not-granted"><aside class="paywall">'
        '<script src="https://cdn.tinypass.com/offer.js"></script>' + notice + "</aside></section>"
    )
    presence = {"dom:paywall", "resource:cdn.tinypass.com"}
    for suffix, expected in (("", presence), (notice, presence | {marker})):
        page = "<article>" + conditional + suffix + "</article>"
        obs = (await PageSignalsProbe().collect(_context(page)))["human.paywall_detected"]
        assert obs.outcome == "observed" and set(obs.value["markers"]) == expected


async def test_dropping_a_conditional_word_does_not_manufacture_a_price_or_gate() -> None:
    unknown = '<span subscriptions-display="granted">not </span>'
    html = (
        "<article><p>Pay " + unknown + "$2 to continue reading.</p>"
        '<div class="gh-post-upgrade-cta"><h2>This post is '
        + unknown
        + "for paying subscribers only.</h2></div>"
        "<aside><p>You have " + unknown + "reached your free article limit.</p>"
        "<button>Subscribe</button><p>$5 per month</p></aside></article>"
    )
    obs = (await PageSignalsProbe().collect(_context(html)))["human.paywall_detected"]
    assert obs.outcome == "no_evidence" and obs.value is None


def _context(html: str | None, *, truncated: bool = False) -> ProbeContext:
    config = ScanConfig(request_delay_seconds=0)
    context = ProbeContext(
        domain="example.org",
        origin="https://example.org",
        config=config,
        client=SiteClient(config),
    )
    if html is None:
        context.shared["robots_allows_followup"] = False
        return context

    record = RequestRecord(
        requested_url="https://example.org/",
        final_url="https://www.example.org/article",
        started_at=datetime.now(UTC),
        elapsed_ms=1,
        status_code=200,
        response_bytes=len(html),
    )
    context.shared.update(
        {
            "robots_allows_followup": True,
            "homepage_html": html,
            "homepage_evidence": Evidence(
                source_url="https://www.example.org/article",
                observed_at=datetime.now(UTC),
                http_status=200,
            ),
            "homepage_response": FetchResult(
                requested_url="https://example.org/",
                final_url="https://www.example.org/article",
                status_code=200,
                headers={"content-type": "text/html"},
                body=html.encode(),
                truncated=truncated,
                error=None,
                evidence=record,
                http_version="HTTP/2",
            ),
        }
    )
    return context


@pytest.mark.asyncio
async def test_collects_explicit_page_access_signals_without_more_requests() -> None:
    html = """
    <html><head>
      <link rel="license" href="/license">
      <script src="https://cdn.cookielaw.org/consent.js"></script>
      <script src="https://www.google.com/recaptcha/api.js"></script>
      <script src="https://cdn.tinypass.com/paywall.js"></script>
      <script type="application/ld+json">
        {
          "@type": "NewsArticle",
          "license": "https://creativecommons.org/licenses/by/4.0/",
          "isAccessibleForFree": false,
          "requiresSubscription": true
        }
      </script>
    </head><body>
      <div id="subscription-wall"></div>
      <noscript>Please enable JavaScript to continue.</noscript>
    </body></html>
    """

    values = await PageSignalsProbe().collect(_context(html))

    assert values["human.paywall_detected"].value["detected"] is True
    assert values["human.paywall_detected"].confidence == Confidence.LIKELY
    assert values["human.cookie_wall_detected"].value == {
        "detected": True,
        "markers": ["resource:cookielaw.org"],
    }
    assert values["human.captcha_detected"].value == {
        "detected": True,
        "markers": ["resource:google.com/recaptcha"],
    }
    assert values["human.javascript_required"].value["detected"] is True
    assert values["legal.license"].value == [
        "https://creativecommons.org/licenses/by/4.0/",
        "https://www.example.org/license",
    ]
    assert values["economic.subscription_required"].value is True


@pytest.mark.asyncio
async def test_absence_is_no_evidence_not_a_negative_finding() -> None:
    values = await PageSignalsProbe().collect(
        _context(
            """
            <html><body>
              <a href="/cookie-policy">Cookie policy</a>
              <a href="/paywall-research">Paywall research</a>
              <p>Our article discusses captcha accessibility.</p>
            </body></html>
            """
        )
    )

    for key in (
        "human.paywall_detected",
        "human.cookie_wall_detected",
        "human.captcha_detected",
        "human.javascript_required",
        "legal.license",
        "economic.subscription_required",
    ):
        assert values[key].value in (None, [])
        assert values[key].confidence == Confidence.NO_EVIDENCE
        assert values[key].outcome == ObservationOutcome.NO_EVIDENCE


@pytest.mark.asyncio
async def test_explicit_subscription_false_is_a_collected_negative() -> None:
    values = await PageSignalsProbe().collect(
        _context(
            """
            <script type="application/ld+json">
              {"@type": "WebSite", "requiresSubscription": "false"}
            </script>
            """
        )
    )

    finding = values["economic.subscription_required"]
    assert finding.value is False
    assert finding.confidence == Confidence.CONFIRMED
    assert finding.outcome == ObservationOutcome.OBSERVED


@pytest.mark.asyncio
async def test_truncated_html_keeps_markers_but_invalidates_absence() -> None:
    values = await PageSignalsProbe().collect(_context('<div id="paywall"></div>', truncated=True))

    assert values["human.paywall_detected"].value["detected"] is True
    assert values["human.paywall_detected"].outcome == ObservationOutcome.OBSERVED
    assert values["human.captcha_detected"].value is None
    assert values["human.captcha_detected"].outcome == ObservationOutcome.ERROR


@pytest.mark.asyncio
async def test_unavailable_homepage_marks_page_signals_skipped() -> None:
    values = await PageSignalsProbe().collect(_context(None))

    assert all(value.value is None for value in values.values())
    assert all(value.confidence == Confidence.UNKNOWN for value in values.values())
    assert all(value.outcome == ObservationOutcome.SKIPPED for value in values.values())


@pytest.mark.asyncio
async def test_resource_markers_require_vendor_hostname_and_path() -> None:
    values = await PageSignalsProbe().collect(
        _context(
            '<script src="https://notgoogle.com/recaptcha/api.js"></script>'
            '<script src="https://example.org/app.js?q=hcaptcha.com"></script>'
            '<script src="https://cookielaw.org.example.org/app.js"></script>'
            '<script src="https://www.google.com/recaptcha-fake/api.js"></script>'
        )
    )
    assert values["human.captcha_detected"].outcome == ObservationOutcome.NO_EVIDENCE
    assert values["human.cookie_wall_detected"].outcome == ObservationOutcome.NO_EVIDENCE


@pytest.mark.asyncio
async def test_protocol_relative_vendor_resource_is_detected() -> None:
    values = await PageSignalsProbe().collect(
        _context('<script src="//www.google.com/recaptcha/api.js"></script>')
    )
    assert values["human.captcha_detected"].outcome == ObservationOutcome.OBSERVED


@pytest.mark.asyncio
async def test_bad_license_link_does_not_discard_other_page_signals() -> None:
    values = await PageSignalsProbe().collect(
        _context('<link rel="license" href="https://[broken/"><div id="paywall"></div>')
    )
    assert values["human.paywall_detected"].outcome == ObservationOutcome.OBSERVED
    assert values["legal.license"].outcome == ObservationOutcome.NO_EVIDENCE


@pytest.mark.parametrize("required", [True, False])
async def test_video_declaration_with_separate_site_and_breadcrumb_nodes(required: bool) -> None:
    # The two niconico controls have distinct scripts; only the video describes this URL.
    page = "https://www.example.org/article"
    docs = [
        {"@type": "VideoObject", "@id": page, "url": page, "requiresSubscription": required},
        {"@type": "WebSite", "url": "https://www.example.org/"},
        {"@type": "BreadcrumbList"},
    ]
    html = "".join(f'<script type="application/ld+json">{json.dumps(doc)}</script>' for doc in docs)
    observations = await PageSignalsProbe().collect(_context(html))
    observation = observations["economic.subscription_required"]
    assert observation.outcome == ObservationOutcome.OBSERVED
    assert observation.value is required


@pytest.mark.parametrize("related", ["ImageObject", "NewsArticle"])
async def test_read_primary_work_not_its_illustration_or_recommendation(related: str) -> None:
    graph = {
        "@graph": [
            {"@type": "WebPage", "mainEntity": {"@id": "#work"}},
            {"@id": "#work", "@type": "Article", "license": "CC BY", "requiresSubscription": False},
            {"@type": related, "license": "Photo only", "requiresSubscription": True},
        ]
    }
    html = (
        '<base href="/research/"><link rel="license" href="terms">'
        '<figure><a rel="license" href="/photo"></a></figure>'
        '<template><a rel="license" href="/hidden"></a></template>'
        f'<script type="application/ld+json; charset=utf-8">{json.dumps(graph)}</script>'
    )
    result = await PageSignalsProbe().collect(_context(html))
    assert result["economic.subscription_required"].value is False
    assert result["legal.license"].value == ["CC BY", "https://www.example.org/research/terms"]


@pytest.mark.parametrize(
    "payload,expected",
    [
        ('[{"@type":"Article","requiresSubscription":true},{"@type":"Article"}]', "error"),
        ('{"@type":"Article","requiresSubscription":[true,false]}', "error"),
        (
            '{"@type":"VideoObject","requiresSubscription":[true,"https://schema.org/False"]}',
            "error",
        ),
        ('{"@type":"Article","isAccessibleForFree":false}', "no_evidence"),
        ('{"@type":"ImageObject","requiresSubscription":true}', "no_evidence"),
        ('{"@type":"Article","requiresSubscription":{"@type":"MediaSubscription"}}', "observed"),
    ],
)
async def test_subscription_scope_and_ambiguity(payload: str, expected: str) -> None:
    values = await PageSignalsProbe().collect(
        _context(f'<script type="application/ld+json">{payload}</script>')
    )
    assert values["economic.subscription_required"].outcome.value == expected


@pytest.mark.parametrize(
    "nodes,license_status,subscription_status",
    [
        ([{"@type": "WebPage"}, {"@type": "WebSite"}], "no_evidence", "no_evidence"),
        (
            [{"@type": "Article", "license": "A"}, {"@type": "Article", "license": "B"}],
            "error",
            "no_evidence",
        ),
        (
            [
                {"@type": "Book", "requiresSubscription": False},
                {"@type": "Book", "requiresSubscription": True},
            ],
            "no_evidence",
            "error",
        ),
        (
            [
                {"@type": "WebPage", "mainEntity": {"@id": "#movie"}},
                {"@type": "WebSite", "example": {"requiresSubscription": True}},
            ],
            "no_evidence",
            "error",
        ),
    ],
)
async def test_ambiguous_identity_only_affects_declarations_that_occur(
    nodes: list[dict[str, object]],
    license_status: str,
    subscription_status: str,
) -> None:
    for graph in (nodes, nodes[::-1]):
        raw = json.dumps({"@graph": graph}).replace(
            "requiresSubscription", r"requires\u0053ubscription"
        )
        html = f'<script type="application/ld+json">{raw}</script>'
        values = await PageSignalsProbe().collect(_context(html))
        assert values["legal.license"].outcome == license_status
        sub = values["economic.subscription_required"]
        assert sub.outcome == subscription_status and sub.value is None
        for broken in (html + '<script type="application/ld+json">{</script>', html[:-6]):
            partial = await PageSignalsProbe().collect(_context(broken))
            assert partial["legal.license"].outcome == "error"
            assert partial["economic.subscription_required"].outcome == "error"


@pytest.mark.parametrize(
    ("alias", "headline", "second_free", "expected"),
    [
        ("https://www.example.org/?p=20", "Same work", None, "observed"),
        ("https://www.example.org/?p=20", "Same work", True, "error"),
        ("https://www.example.org/?p=20", "Different work", None, "no_evidence"),
        ("https://other.example.org/?p=20", "Same work", None, "no_evidence"),
        ("https://[invalid/", "Same work", None, "no_evidence"),
    ],
)
async def test_canonical_and_short_url_must_describe_one_article(
    alias: str, headline: str, second_free: bool | None, expected: str
) -> None:
    # Structural reduction of the Daily Record capture: separate article descriptions
    # on the same page, only one of which reports the free-access flag.
    page = "https://www.example.org/article"
    article = {"@type": "NewsArticle", "mainEntityOfPage": {"@id": page}}
    graph = [
        {"@type": "WebPage", "@id": page, "url": alias},
        {**article, "headline": "Same work", "url": alias, "isAccessibleForFree": False},
    ]
    analytics: dict[str, object] = {**article, "headline": headline, "url": page}
    if second_free is not None:
        analytics["isAccessibleForFree"] = second_free
    scripts = [
        f'<script type="application/ld+json">{json.dumps(doc)}</script>'
        for doc in ({"@graph": graph}, analytics)
    ]
    for html in ("".join(scripts), "".join(reversed(scripts))):
        result = await PageSignalsProbe().collect(_context(html))
        paid = result["human.paywall_detected"]
        assert paid.outcome.value == expected
        if expected == "observed":
            assert paid.value["markers"] == ["jsonld:isAccessibleForFree=false"]
        assert result["economic.subscription_required"].value is None


async def test_incomplete_graph_does_not_establish_a_paid_work() -> None:
    html = (
        '<script type="application/ld+json">'
        '{"@type":"NewsArticle","isAccessibleForFree":false}</script>'
    )
    result = await PageSignalsProbe().collect(_context(html, truncated=True))
    assert result["human.paywall_detected"].outcome == ObservationOutcome.ERROR
    result = await PageSignalsProbe().collect(
        _context('<aside class="paywall"></aside>' + html, truncated=True)
    )
    assert result["human.paywall_detected"].value["markers"] == ["dom:paywall"]


_GHOST_HEADING = '<h4 class="gh-cta-title">This post is for paying subscribers only</h4>'
_GHOST_GATE = '<section class="gh-cta">' + _GHOST_HEADING + "</section>"
_GHOST_ARTICLE = (
    '<article class="single-post"><div class="gh-content">' + _GHOST_GATE + "</div></article>"
)
_GHOST_POST = '<body class="post-template"><main>' + _GHOST_ARTICLE + "</main></body>"
_MEMBERS_GATE = '<div class="members-cta"><h2>This post is for paying subscribers only</h2></div>'
_MEMBERS_POST = (
    '<body class="post-template"><main><article class="post-section"><div class="post-content">'
    + _MEMBERS_GATE
    + '</div></article><article class="item">Related reading</article></main></body>'
)


@pytest.mark.parametrize(
    ("html", "detected"),
    [
        (_GHOST_POST, True),
        (_MEMBERS_POST, True),
        (_MEMBERS_POST.replace("paying subscribers", "subscribers"), False),
        (_MEMBERS_POST.replace("post-section", "item"), False),
        (_MEMBERS_POST.replace("post-content", "post-sidebar"), False),
        (_MEMBERS_POST.replace("members-cta", "members-cta-teaser"), False),
        (_MEMBERS_POST.replace(_MEMBERS_GATE, "<aside>" + _MEMBERS_GATE + "</aside>"), False),
        (_MEMBERS_POST.replace("<h2>", "<h2 hidden>"), False),
        (_MEMBERS_POST.replace("</article>", "", 1), False),
        (_GHOST_POST.replace("paying", "<b>paying</b>"), True),
        (_GHOST_POST.replace("</main>", "<article>Related story</article></main>"), True),
        (_GHOST_POST.replace("paying subscribers only", "subscribers only (it's free!)"), False),
        (
            _GHOST_POST.replace("This post is for paying subscribers only", "Upgrade for more"),
            False,
        ),
        (_GHOST_POST.replace("post-template", "home-template"), False),
        (_GHOST_POST.replace("single-post", "post-card"), False),
        (_GHOST_POST.replace("gh-content", "related-stories"), False),
        (_GHOST_POST.replace("gh-cta-title", "promotional-heading"), False),
        (_GHOST_POST.replace(_GHOST_GATE, "<blockquote>" + _GHOST_GATE + "</blockquote>"), False),
        (_GHOST_POST.replace(_GHOST_GATE, "<aside>" + _GHOST_GATE + "</aside>"), False),
        (_GHOST_POST.replace("<section ", "<section hidden "), False),
        (_GHOST_POST.replace("<h4 ", '<h4 style="display: none" '), False),
        (_GHOST_POST.replace("</h4>", " " * 260 + "in this marketing example</h4>"), False),
        (_GHOST_POST.replace("</article>", ""), False),
        (_GHOST_POST.replace(_GHOST_ARTICLE, _GHOST_ARTICLE * 2), False),
        (
            '<aside class="gh-post-upgrade-cta"><h2>This post is for paying subscribers only'
            + " " * 520
            + "in this example.</h2></aside>",
            False,
        ),
    ],
)
async def test_work_specific_ghost_theme_gate(html: str, detected: bool) -> None:
    values = await PageSignalsProbe().collect(_context(html))
    paid = values["human.paywall_detected"]
    assert (paid.outcome == ObservationOutcome.OBSERVED) is detected
    if detected:
        assert paid.value["markers"] == ["text:subscription-notice"]


@pytest.mark.parametrize(
    ("html", "detected"),
    [
        (
            '<aside class="gh-post-upgrade-cta">'
            "<h2>This post is for paying subscribers only</h2></aside>",
            True,
        ),
        (
            '<h2 id="put-a-paywall-on-gated-posts">This post is for paying subscribers only</h2>',
            False,
        ),
        ('<div class="cta-section"></div><h2>This post is for paying subscribers only</h2>', False),
        ('<div class="cta-section"><h2>This post is for subscribers only</h2></div>', False),
        (
            '<aside aria-label="Subscriber content"><h2>The rest of this article is for '
            "<b>paid</b> subscribers.</h2></aside>",
            True,
        ),
        (
            '<aside aria-label="Subscriber content"><h2>The rest of this article is for '
            "subscribers</h2></aside>",
            False,
        ),
        ("<nav><h2>The rest of this article is for paid subscribers</h2></nav>", False),
    ],
)
async def test_paid_notice_needs_the_gate_and_paid_wording(html: str, detected: bool) -> None:
    result = await PageSignalsProbe().collect(_context(html))
    assert bool(result["human.paywall_detected"].value) is detected


def test_standalone_password_and_quoted_login_examples_are_not_form_gates() -> None:
    from web_openness.probes.page_signals import PageSignalsHTMLParser

    parser = PageSignalsHTMLParser()
    parser.feed('<input type="password"><code>You must login to view the secure area!</code>')
    assert not parser.has_password and not parser.login_notice


@pytest.mark.parametrize(
    ("sub", "expected"),
    [
        ([{"@type": "https://schema.org/MediaSubscription"}], "observed"),
        ([False, {"@type": "MediaSubscription"}], "error"),
        ([False, {"@type": "Offer"}], "error"),
    ],
)
async def test_mixed_subscription_values_do_not_invalidate_a_license(
    sub: object, expected: str
) -> None:
    work = {"@type": "AudioObject", "license": "CC0", "requiresSubscription": sub}
    values = await PageSignalsProbe().collect(
        _context(f'<script type="application/ld+json">{json.dumps(work)}</script>')
    )
    assert values["economic.subscription_required"].outcome.value == expected
    assert values["legal.license"].value == ["CC0"]


@pytest.mark.parametrize(
    "reference,plan_types,expected",
    [
        ("#plan", [["Thing", "https://schema.org/MediaSubscription"]], "observed"),
        ("#plan", ["MediaSubscription", "Offer"], "error"),
        ("#plan", ["Offer"], "error"),
        ("#other", ["MediaSubscription"], "error"),
        ("https://other.example/plan", ["MediaSubscription"], "error"),
    ],
)
async def test_only_resolve_unambiguous_local_work_plan_references(
    reference: str, plan_types: list[object], expected: str
) -> None:
    graph = [
        {"@type": "VideoObject", "requiresSubscription": {"@id": reference}},
        *({"@type": kind, "@id": "#plan"} for kind in plan_types),
    ]
    html = f'<script type="application/ld+json">{json.dumps({"@graph": graph})}</script>'
    result = (await PageSignalsProbe().collect(_context(html)))["economic.subscription_required"]
    assert result.outcome == expected
    assert result.value is (True if expected == "observed" else None)


async def test_subscription_notice_is_distinct_from_optional_subscription_link() -> None:
    result = await PageSignalsProbe().collect(
        _context(
            "<a>Subscribe to our newsletter</a><script>Subscribe to continue reading.</script>"
        )
    )
    assert result["human.paywall_detected"].value is None
    result = await PageSignalsProbe().collect(
        _context("<p>This is a preview of subscription content.</p>")
    )
    assert result["human.paywall_detected"].value["markers"] == ["text:subscription-notice"]


_CATEGORY_PAGE = """
<body class="single-post category-features"><main>
<div class="wp-block-post-content"><p>Preview.</p>
<div class="passport-marketing-page">
<div class="wp-block-passport-logged-out-view">
<p><strong>Subscribe to The Journal for full access.</strong></p>
<p><strong>£8</strong> / month <em>or</em> <strong>£80</strong> / year</p>
</div>
<p>With The Journal you get access to the subscriber-only
<a href="https://www.example.org/category/features/">Features</a> and a podcast.</p>
</div></div></main></body>
"""


async def test_priced_plan_must_name_the_selected_posts_category() -> None:
    values = await PageSignalsProbe().collect(_context(_CATEGORY_PAGE))
    result = values["human.paywall_detected"]
    assert result.value["markers"] == ["text:paid-category-offer"]
    assert result.confidence == Confidence.POSSIBLE
    assert values["economic.subscription_required"].outcome == "no_evidence"


@pytest.mark.parametrize(
    "page",
    [
        _CATEGORY_PAGE.replace("single-post", "archive"),
        _CATEGORY_PAGE.replace("category-features", "category-free"),
        _CATEGORY_PAGE.replace("wp-block-post-content", "sidebar"),
        _CATEGORY_PAGE.replace("www.example.org", "other.example.org"),
        _CATEGORY_PAGE.replace("/features/", "/features/?plan=other"),
        _CATEGORY_PAGE.replace("With The Journal", "With Another Plan"),
        _CATEGORY_PAGE.replace("subscriber-only", "free"),
        _CATEGORY_PAGE.replace("£8", "£0"),
        _CATEGORY_PAGE.replace("<p>With", "<p hidden>With"),
        _CATEGORY_PAGE.replace("<p>With", "<p>Register for free</p><p>With"),
        _CATEGORY_PAGE.replace("</div></div></main>", "</div></main>"),
        _CATEGORY_PAGE + '<script type="application/ld+json">'
        '{"@type":"Article","isAccessibleForFree":true}</script>',
    ],
)
async def test_promotion_or_conflicting_offer_is_not_a_paid_category(page: str) -> None:
    fields = await PageSignalsProbe().collect(_context(page))
    assert fields["human.paywall_detected"].outcome == "no_evidence"


async def test_zenodo_uses_a_full_schema_iri_not_a_short_type_name() -> None:
    html = (
        '<script type="application/ld+json">{"@type":"https://schema.org/Dataset",'
        '"url":"https://www.example.org/article","license":"CC BY 4.0"}</script>'
    )
    result = await PageSignalsProbe().collect(_context(html))
    assert result["legal.license"].value == ["CC BY 4.0"]
