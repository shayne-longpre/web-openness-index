"""Passage-reader experiments run offline; no additional interpretation of website permissions."""

import hashlib
import importlib
import json
from pathlib import Path
from typing import Any

import pytest

from web_openness.probes.policy_signals import _DocumentTextParser, analyze_public_text
from web_openness.validation import Label

URL = "https://example.org/terms"


@pytest.fixture(autouse=True)
def _scripts(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "scripts"))


def read_passages(text: str, url: str, *, html: bool = False) -> Any:
    return importlib.import_module("policy_passages").read_passages(text, url, html=html)


@pytest.mark.parametrize(
    ("text", "field", "actor", "material", "condition"),
    [
        (
            "No individual may engage in scraping data from Example.",
            "scraping",
            "individual",
            "data from Example",
            None,
        ),
        (
            "You may not use our articles to train AI models without our written consent.",
            "ai",
            "You",
            "our articles",
            "without our written consent",
        ),
        (
            "You must not systematically collect data from the Services "
            "for the purpose of creating a database.",
            "scraping",
            "You",
            "data from the Services",
            "for the purpose of creating a database",
        ),
    ],
)
def test_clause_has_grounded_slots(
    text: str, field: str, actor: str, material: str, condition: str | None
) -> None:
    (row,) = read_passages(text, URL)
    assert (row.field, row.actor, row.material, row.condition) == (
        field,
        actor,
        material,
        condition,
    )
    assert row.activity in row.passage and row.witness == hashlib.sha256(text.encode()).hexdigest()


@pytest.mark.parametrize(
    "text",
    [
        "Our journalists may not use our content to train AI.",
        "You may use our articles to train AI models.",
        "You must not refuse to let researchers scrape our site.",
        "You must not train interns to use our AI tool.",
        "You must not use our content to train medical staff, even if they use AI models.",
        "You may not publish tutorials about scraping our articles.",
        "You may not scrape data from Other.",
        "You must not use the index to train AI models except with our articles.",
        "You must not use our AI service to generate news stories.",
        "Examples of unenforceable terms: You must not scrape our website.",
        "What is permitted\n- Scraping our site.",
    ],
)
def test_no_visitor_restriction_is_inferred(text: str) -> None:
    assert not read_passages(text, URL)


def test_in_sibling_lists_grammar_and_evidence_do_not_leak() -> None:
    heading = "In particular, you agree that, you must not:"
    item = "Use software to extract Material from our website unless we agree in writing;"
    protected = "Use Material to train AI models."
    text = f"{heading}\n{item}\n{protected}\nUse our articles to train AI models."
    (row,) = read_passages(text, URL)
    assert row.condition is None and row.material == "Material"
    assert row.passage == f"{heading}\nMaterial from our website\n{protected}"
    assert not read_passages(protected, URL)


def test_header_list_rate_limit_and_named_training_exception_are_scoped() -> None:
    html = (
        "<section><p><strong>Training: not licensed, with one exception: IndexBot.</strong></p>"
        "<p>This policy applies to all content.</p></section>"
        "<section><h2>What is prohibited</h2><ul><li>Bulk scraping the site at a rate exceeding "
        "ordinary indexing.</li></ul></section><section><ul>"
        "<li>Scraping our site.</li></ul></section>"
    )
    ai, scrape = read_passages(html, URL, html=True)
    assert ai.field == "ai" and ai.condition == "with one exception: IndexBot"
    assert (
        scrape.field == "scraping" and scrape.condition == "at a rate exceeding ordinary indexing"
    )
    assert "What is prohibited\n" in scrape.passage
    assert (
        read_passages(
            html.replace("<p>This policy", "</section><section><p>This policy"), URL, html=True
        )[0].field
        != "ai"
    )


@pytest.mark.parametrize(
    "html",
    [
        "<blockquote><p>You must not scrape our site.</p></blockquote>",
        "<p hidden>You must not scrape our site.</p>",
        "<p>You may not <q>pretend to</q> scrape our articles.</p>",
        "<h2>What is prohibited</h2><p>Other examples</p><ul><li>Scraping our site.</li></ul>",
        "<section><h2>What is prohibited</h2></section><ul><li>Scraping our site.</li></ul>",
        "<section><p>You must not scrape our site.</p>",
        "<p>You must not scrape our site.</div>",
    ],
)
def test_inert_ambiguous_or_malformed_html_abstains(html: str) -> None:
    assert not read_passages(html, URL, html=True)


def test_no_document_wide_permission_inferred_from_two_different_uses() -> None:
    text = (
        "You may scrape the site to compile a search index. "
        "You must not scrape this site for the purpose of creating a commercial database."
    )
    (row,) = read_passages(text, URL)
    assert row.condition == "for the purpose of creating a commercial database"
    assert "search index" not in row.passage


def test_selected_page_trial_on_existing_private_inputs() -> None:
    root = Path(__file__).resolve().parents[1]
    data = root / "data/validation"
    known = data / "list-policy-pair-december"
    fresh = data / "permission-first-live"
    cases = {
        "mindwell-terms": known,
        "repit-policy": known,
        "gtm-directory-policy": fresh,
        "scrape-this-site-faq": fresh,
    }
    if not all((p / f"{name}-inputs.json").exists() for name, p in cases.items()):
        pytest.skip("original private HTML captures not present")
    labels = [
        Label.model_validate(row)
        for row in json.loads(
            (root / "validation/labels-permission-first-known.json").read_bytes()
        )["labels"]
    ]
    for name, folder in cases.items():
        responses = json.loads((folder / f"{name}-inputs.json").read_bytes())
        if name == "scrape-this-site-faq":
            assert len(responses) == 1 and responses[0]["requested_url"].endswith("/robots.txt")
            assert "Disallow: /faq/" in responses[0]["text"]
            continue  # Neither reader received the selected page; no negative label credit.
        assert len(responses) == 2
        page = responses[-1]
        html, url = page["text"], page["requested_url"]
        assert page["status"] == 200 and not page["truncated"] and not page["error"]
        assert hashlib.sha256(html.encode()).hexdigest() == page["sha256"]
        parser = _DocumentTextParser()
        parser.feed(html)
        current = analyze_public_text(
            parser.text, url, policy_text=parser.policy_text, scoped_rules=parser.clauses.rules
        )
        if name == "gtm-directory-policy":
            assert not current.ai and not current.scraping
            clauses = {f.field: f for f in read_passages(html, url, html=True)}
            assert clauses["ai"].condition == "with one exception: Google-Extended"
            assert (
                clauses["scraping"].condition
                == "at a rate exceeding what is necessary for organic search indexing"
            )
            # AI-only fallback uses the first clause; scraping remains the production miss.
        else:
            for label in (label for label in labels if label.case == name):
                field = "scraping" if "scraping" in label.signal else "ai"
                declarations = [d.as_dict() for d in getattr(current, field)]
                assert label.policy_witness and label.policy_witness.matches(
                    {"declarations": declarations}
                )
                # No candidate clause can replace an existing positive.


async def test_mixed_finalist_never_changes_the_scraping_field(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "scripts"))
    reader = importlib.import_module("replay_full_policy").read_policy
    content = (
        b"No individual may engage in scraping data from Example. "
        b"You may not use content, data, or materials from the Service for the purpose of "
        b"developing, training, or refining artificial intelligence or machine learning "
        b"models without our written consent."
    )
    baseline = await reader(URL, content, witness_audit=True)
    candidate = await reader(URL, content, reader="ai-fallback", witness_audit=True)
    assert baseline["scraping"] == candidate["scraping"]
    assert not baseline["ai"]["rules"]
    (rule,) = candidate["ai"]["rules"]
    assert rule["qualified"] and rule["witness"] and "condition" in rule["source_ranges"]
    assert "written consent" not in json.dumps(candidate)
