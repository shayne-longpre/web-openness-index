from web_openness.article_text import MAX_DOCUMENT_CHARS, article_fingerprint
from web_openness.probes.policy_signals import TextFindings, analyze_public_text


def test_same_work_different_navigation_and_markup() -> None:
    original = "<article><p>The <b>first</b> report.</p><p>Second line.</p></article>"
    rendered = (
        "<article><header><p>Live clock</p></header><p>The   first report.</p>"
        "<p>Second line.</p><aside><p>Subscribe</p></aside></article>"
    )
    key = article_fingerprint(original)
    assert key and key == article_fingerprint(rendered)
    assert key != article_fingerprint(rendered.replace("Second line", "Edited line"))
    titled = original.replace("<article>", "<article><header><h1>Report</h1></header>")
    assert key == article_fingerprint(titled + "<article><p>Related post</p></article>")
    assert article_fingerprint(titled * 2) is None
    for text in (
        original * 2,
        "<main><p>Text</p></main>",
        "<article><p>Truncated",
        "<article></article>",
        original + " " * MAX_DOCUMENT_CHARS,
    ):
        assert article_fingerprint(text) is None


def test_meter_and_free_registration_are_distinct_from_an_optional_signup() -> None:
    def findings(text: str) -> TextFindings:
        return analyze_public_text(text, "https://example.org/story")

    assert findings("You will hit a paywall when opening your third article.").metering
    assert not findings("A third article about the paywall is coming.").metering
    assert findings("Sign up for free to unlock the rest.").registration_required
    assert not findings("Subscribe for free to receive the latest articles.").registration_required
