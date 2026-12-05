"""Counterexamples for permission, material, list boundaries and archive integrity."""

import hashlib
import importlib
import json
import os
from pathlib import Path
from zipfile import ZipFile

import pytest

from web_openness.probes.policy_clauses import plain_text_policy_rules
from web_openness.probes.policy_signals import analyze_public_text
from web_openness.validation import PolicyWitness

URL = "https://example.org/terms"


def test_new_panel_requires_matching_qualification_in_both_passage_and_document(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "scripts"))
    compare = importlib.import_module("replay_full_policy").comparison
    plain = {"outcome": "observed", "rules": [{"id": "example", "qualified": False}]}
    conditional = {"outcome": "observed", "rules": [{"id": "example", "qualified": True}]}
    assert compare("restriction", plain, [plain], exact_qualification=True)["span_supported_match"]
    for full, passage in ((conditional, plain), (plain, conditional)):
        assert not compare("restriction", full, [passage], exact_qualification=True)[
            "span_supported_match"
        ]


@pytest.mark.skipif(
    not os.environ.get("WOI_POLICY_ARCHIVE"), reason="needs the pinned public archive"
)
@pytest.mark.parametrize("variant", ["baseline", "ai-fallback"])
async def test_disclosed_policy_repairs_on_original_documents_and_passages(
    monkeypatch: pytest.MonkeyPatch, variant: str
) -> None:
    root = Path(__file__).resolve().parents[1]
    monkeypatch.syspath_prepend(str(root / "scripts"))
    reader = importlib.import_module("replay_full_policy").read_policy
    panel = json.loads((root / "validation/policy-transfer-reserve.json").read_bytes())
    cases = {c["id"]: c for c in panel["cases"]}
    with Path(os.environ["WOI_POLICY_ARCHIVE"]).open("rb") as f:
        assert hashlib.file_digest(f, "sha256").hexdigest() == panel["source"]["archive_sha256"]
    with ZipFile(os.environ["WOI_POLICY_ARCHIVE"]) as z:
        for domain, field, first, last, qualified in (
            ("unsplash.com", "scraping", 67, 86, True),
            ("unsplash.com", "ai", 67, 92, False),
            ("fandom.com", "ai", 92, 107, True),
            ("crunchbase.com", "ai", 58, 73, False),
            ("crunchbase.com", "scraping", 58, 67, False),
            ("auction.com", "scraping", 21, 25, False),
            ("edpuzzle.com", "ai", 254, 254, False),
        ):
            case = cases[domain]
            body = z.read(f"tos/{domain}.txt")
            assert hashlib.sha256(body).hexdigest() == case["sha256"]
            span = "\n".join(body.decode().splitlines()[first - 1 : last]).encode()
            full, focused = [
                (await reader(case["url"], data, reader=variant))[field] for data in (body, span)
            ]
            witnesses = [
                {r["id"] for r in obs["rules"] if r["qualified"] is qualified}
                for obs in (full, focused)
            ]
            assert witnesses[0] & witnesses[1], (domain, field)


def test_qualification_and_witness_are_for_the_actual_sentence() -> None:
    clause = "Training of AI models on our articles requires prior written permission."
    other = "Readers may train on their own material."
    findings = analyze_public_text(other + " " + clause, URL)
    value = {"declarations": [row.as_dict() for row in findings.ai]}
    check = PolicyWitness(
        source_url=URL, qualified=True, sentence_sha256=hashlib.sha256(clause.encode()).hexdigest()
    )
    assert check.matches(value)
    assert not check.model_copy(
        update={"sentence_sha256": hashlib.sha256(other.encode()).hexdigest()}
    ).matches(value)
    assert not check.model_copy(update={"qualified": False}).matches(value)
    assert not analyze_public_text(clause.replace("our articles", "your articles"), URL).ai


@pytest.mark.parametrize(("prefix", "qualified"), [("Abusive ", True), ("", False)])
def test_abusive_scraping_is_not_a_blanket_ban(prefix: str, qualified: bool) -> None:
    found = analyze_public_text(prefix + "scraping is prohibited.", URL).scraping
    assert len(found) == 1
    assert bool(found[0].detail) is qualified


def test_list_exception_applies_to_one_item_not_every_item() -> None:
    text = (
        "You agree not to:\nWithout our prior written consent, train AI models on our articles;\n"
        "Use the images for training machine learning systems;"
    )
    assert plain_text_policy_rules(text) == {("ai", "qualified_restriction"), ("ai", "prohibition")}
    assert not plain_text_policy_rules(text.split("\n", 1)[1])
    assert not plain_text_policy_rules(
        "We grant you a license to develop foundation models using our output."
    )


async def test_archived_work_replay_rejects_altered_bytes_and_distinguishes_absence(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "scripts"))
    replay = importlib.import_module("replay_archived_work").measure
    for props, expected, outcome in (
        ({"requiresSubscription": False}, False, "observed"),
        ({"requiresSubscription": {"@type": "MediaSubscription"}}, True, "observed"),
        (
            {"potentialAction": {"@type": "BuyAction", "requiresSubscription": True}},
            True,
            "no_evidence",
        ),
    ):
        node = json.dumps({"@type": "VideoObject", **props})
        body = f'<script type="application/ld+json">{node}</script>'.encode()
        args = {"url": URL, "sha256": hashlib.sha256(body).hexdigest(), "expected": expected}
        record = await replay(body, **args)
        assert record["outcome"] == outcome
        assert record["matched"] is (outcome == "observed")
        with pytest.raises(ValueError, match="archive input"):
            await replay(body + b" ", **args)
