"""Protocol examples, negative controls and optional saved-page replays. No network."""

import hashlib
import json
from pathlib import Path

import pytest

from web_openness.reuse_access import reuse_access


def test_ai_preferences_are_literal_and_scoped_not_resolved() -> None:
    # IETF draft-ietf-aipref-attach-05 §3.4 and draft-ietf-aipref-vocab-09 §6.
    robots = """\ufeffUser-agent: *
    Allow: /
    Disallow: /never/
    Content-Usage: train-ai=n
    Content-Usage: /ai-ok/ train-ai=y # search=n
    User-agent: ExampleBot
    Allow: /
    Content-Usage: train-ai=y
    Content-Signal: search=no
    """
    headers = {"Content-Usage": "train-ai=y, search=y, train-ai=n, ai-use=n, future=y"}
    assert reuse_access("", headers, robots, 200) == {
        "content_usage": {
            "header": {"train-ai": ["n"], "search": ["y"], "ai-use": ["n"]},
            "robots": {"train-ai": ["n", "y"]},
            "robots_path": {"train-ai": ["y"]},
        }
    }


@pytest.mark.parametrize(
    "text",
    [
        "train-ai=n, Search=y",
        'train-ai=y, search="n"',
        'note="private, train-ai=n, tag"',
        "train-ai=y;condition=n",
        "train-ai=n,",
        "train-ai=y".ljust(4096),
    ],
)
def test_unsupported_dictionaries_cannot_leak_a_partial_grant(text: str) -> None:
    result = reuse_access("", {"content-usage": text}, "", 200)
    assert result == {"unrecognized": ["content_usage_header"]}


def test_unknown_preference_is_not_a_yes() -> None:
    result = reuse_access("", {"content-usage": "train-ai=y, train-ai, ai-use=yes"}, "", 200)
    assert result == {"content_usage": {"header": {"train-ai": ["unknown"], "ai-use": ["unknown"]}}}
    assert reuse_access("", {"Content-Usage": "future=y"}, "", 200) == {
        "unrecognized": ["content_usage_header"]
    }


def test_vocabulary_changes_are_visible_not_normalized_away() -> None:
    rules = "User-agent: *\nContent-Usage: ai=n, train-ai=y\nContent-Usage: /other/ ai=y"
    assert reuse_access("", {}, rules, None) == {
        "content_usage": {
            "robots": {"ai": ["n"], "train-ai": ["y"]},
            "robots_path": {"ai": ["y"]},
        }
    }


def test_tdm_declarations_keep_disagreements_and_do_not_copy_policy_urls() -> None:
    # TDMRep §6.2-3: report the observations, not a legal interpretation.
    html = """<head>
    <meta name="tdm-reservation" content="0">
    <meta name="tdm-policy" content="https://example.org/secret">
    <meta name="TDM-Reservation" content="1">
    </head>"""
    assert reuse_access(html, {"TDM-Reservation": "1"}, "", 200) == {
        "tdm_reservation": {"header": ["1"], "meta": ["0", "1"]}
    }
    assert reuse_access("", {"TDM-Reservation": "yes"}, "", 200) == {
        "tdm_reservation": {"header": ["unknown"]}
    }


def test_tdm_meta_must_precede_even_an_implicit_body() -> None:
    tag = '<meta name="tdm-reservation" content="1">'
    head = "\ufeff<title>A</title><script>x</script><style>b{}</style>"
    assert reuse_access(head + tag, {}, "", 200) == {"tdm_reservation": {"meta": ["1"]}}
    for body in ("<body>", "</head>", "<main>", "Content", "<p>Text</p>"):
        assert reuse_access(head + body + tag, {}, "", 200) == {}


def test_header_prefixes_are_not_complete_terms() -> None:
    assert reuse_access("", {"tdm-reservation": "1".ljust(4096)}, "", 200) == {
        "tdm_reservation": {"header": ["unknown"]}
    }
    assert reuse_access("", {"crawler-price": "USD 1".ljust(4096)}, "", 402) == {
        "unrecognized": ["crawler_price"]
    }
    link = '<https://example.org/rsl>; rel=license; type="application/rsl+xml", broken'
    assert reuse_access("", {"link": link}, "", 200) == {"unrecognized": ["rsl_http_link"]}


def test_rsl_associations_do_not_identify_a_price_or_validate_the_license() -> None:
    # RSL 1.0 §4.4-6. A link or a typed script is a discovery clue only.
    link = (
        '<https://example.org/elsewhere>; rel="alternate"; title="license, example", '
        '<https://example.org/a,b?access=private>; rel="license"; type="application/rsl+xml"'
    )
    html = """<link rel="license" type="application/rsl+xml" href="https://e.org/x">
    <script type="application/rsl+xml"><rsl><content url="/a"/></rsl></script>"""
    assert reuse_access(html, {"Link": link}, "License: https://e.org/x", 200) == {
        "license_hints": ["robots_license", "rsl_html_link", "rsl_http_link", "rsl_script_type"]
    }
    assert reuse_access(html, {"Link": link}, "", 402) == {"license_hints": ["rsl_http_link"]}


@pytest.mark.parametrize("status", [None, 200, 403, 429])
def test_price_header_without_402_does_not_establish_an_offer(status: int | None) -> None:
    assert reuse_access("", {"crawler-price": "USD 3.14"}, "", status) == {}


def test_price_is_declarative_and_no_payment_payload_is_retained() -> None:
    # Cloudflare Pay Per Crawl, advanced configuration, "Dynamic pricing".
    headers = {"Crawler-Price": "USD 3.14", "Payment-Required": "private", "Set-Cookie": "x=y"}
    assert reuse_access("", headers, "", 402) == {"crawler_price_usd": "3.14"}
    assert reuse_access("", {}, "", 402) == {}
    for invalid in ("USD 1, USD 2", "1", "EUR 2", "USD -1", "USD Inf", "USD 1.0;private"):
        assert reuse_access("", {"crawler-price": invalid}, "", 402) == {
            "unrecognized": ["crawler_price"]
        }


def test_inert_or_untyped_declarations_and_policy_prose_are_not_permission() -> None:
    html = """
    <template><meta name="tdm-reservation" content="1"></template>
    <script>const example = '<meta name="tdm-reservation" content="0">'</script>
    <title><meta name="tdm-reservation" content="1"></title>
    <link rel="license" href="https://example.org/rsl.xml">
    <link rel="license" type="application/rsl+xml" href="/relative">
    <body><code>Content-Usage: train-ai=n</code><code>tdm-reservation: 1</code></body>
    """
    link = '<https://e.org/license>; anchor="#other"; rel=license; type="application/rsl+xml"'
    robots = "# License: https://e.org/file\nLicense: https://secret@example.org/ignored"
    assert reuse_access(html, {"link": link}, robots, 200) == {}


def test_content_signal_template_requires_both_markers_and_an_enclosed_directive() -> None:
    start = "# BEGIN Cloudflare Managed content\n"
    rules = "User-agent: *\nContent-signal: search=yes, ai-train=no\n"
    end = "# END Cloudflare Managed Content\n"
    assert reuse_access("", {}, start + rules + end, None) == {
        "content_signal_template": "cloudflare"
    }
    for text in (rules, start + rules, rules + end, start + end + rules):
        assert reuse_access("", {}, text, None) == {}


def test_bad_markup_does_not_erase_headers_or_rules() -> None:
    result = reuse_access(
        "<![broken]>", {"tdm-reservation": "1"}, "License: https://example.org/rsl", 200
    )
    assert result == {
        "unrecognized": ["html"],
        "tdm_reservation": {"header": ["1"]},
        "license_hints": ["robots_license"],
    }


def test_retained_public_case_and_prose_controls() -> None:
    # Last directive from the recorded Guardian file, plus two articles discussing
    # headers in prose. Header values were not preserved in these early captures.
    guardian = "License: https://theguardian.com/license.xml"
    positive = {"license_hints": ["robots_license"]}
    assert reuse_access("", {}, guardian, None) == positive
    root = Path(__file__).resolve().parents[1] / "data/validation"
    for slug, idx, sha, expected in (
        (
            "2026-11-29-priority/guardian-policy",
            0,
            "3387cd8d393a0c257e687ce63fcf30558ada1eb1fc167bfc51cb216e29005db2",
            positive,
        ),
        (
            "list-policy-pair-december/repit-policy",
            1,
            "5c7c9bbe71068898b56cff57ada8f6770b5ff4a656fffa48b53ff83af24a0c90",
            {},
        ),
        (
            "permission-first-live/gtm-directory-policy",
            1,
            "c8aa6c80e201e2e4f22c939270101741cf5a7fe843c43d03c013452adbf54b9e",
            {},
        ),
    ):
        path = root / (slug + "-inputs.json")
        if path.is_file():
            record = json.loads(path.read_text())[idx]
            text = record["text"]
            assert not record["truncated"] and hashlib.sha256(text.encode()).hexdigest() == sha
            assert reuse_access(text if idx else "", {}, "" if idx else text, 200) == expected
