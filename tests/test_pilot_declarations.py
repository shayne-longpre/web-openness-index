"""Only the same verified HTML can close a historical declaration gap."""

import gzip
import hashlib
import json
from copy import deepcopy
from dataclasses import replace
from importlib import import_module
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

from web_openness.agent_capabilities import agent_capabilities


@pytest.fixture
def replay(monkeypatch: pytest.MonkeyPatch) -> tuple[ModuleType, dict[str, Any], dict[str, Any]]:
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1]))
    module = import_module("scripts.pilot_declarations")
    html = '<script type="application/ld+json">[{"@type":"WebSite"},{"@type":"WebPage"}]</script>'
    at = "2026-12-19T14:00:00+00:00"
    digest = hashlib.sha256(html.encode()).hexdigest()
    receipt = dict(
        url="https://a.org/",
        headers={"content-type": "text/html"},
        status=200,
        at=at,
        sha256=digest,
        text=html,
        error=None,
        cookie_names=[],
        robots_tags=[],
        truncated=False,
    )
    visit = dict(host="a.org", source="crux-wave-1", requests=[receipt])
    monkeypatch.setattr(module.sources, "primary", lambda t: visit)
    original = dict(
        host="a.org",
        sample="a.org",
        source=visit["source"],
        at=at,
        html_sha256=digest,
        page_outcome="html",
        cells={key: dict(status="unknown", reason=module.PREVIOUS_GAP) for key in module.FIELDS},
    )
    return module, dict(sample="a.org", project=original, ever_measured=[]), receipt


async def test_script_placeholder_needs_complete_lossless_bytes(
    replay: tuple[ModuleType, dict[str, Any], dict[str, Any]],
) -> None:
    # Reduced from a decoder in the Dec 20 Dailymotion response. The replacement
    # symbols are fallback values in code, not artifacts introduced by our decoder.
    module, row, receipt = replay
    html = """<script>const map = {"%FF":"��"}; map['%C2']='�';</script>"""
    digest = hashlib.sha256(html.encode()).hexdigest()
    receipt.update(text=html, sha256=digest)
    row["project"].update(
        html_sha256=digest, cells={k: {"status": "unknown"} for k in module.DISCOVERY}
    )
    page = await module.sources.saved_page(receipt)
    assert agent_capabilities(html, {})["html_incomplete"]
    for invalid in (
        replace(page, truncated=True),
        replace(page, status_code=403),
        replace(page, error="timeout"),
        replace(page, headers={"content-type": "text/html; charset=not-a-codec"}),
        replace(page, body=page.body.replace("�".encode(), b"\xff")),
        replace(page, evidence=page.evidence.model_copy(update={"content_sha256": "wrong"})),
    ):
        assert agent_capabilities(html, invalid.headers, source=invalid)["html_incomplete"]

    await module.rescore([row], {"a.org": {"host": "a.org"}})
    cells = row["declaration_replay"]["cells"]
    for key in ("agent.webmcp_forms", "agent.webmcp_reference", "agent.access_declarations"):
        assert cells[key] == {"status": "no_evidence"}
    assert cells["agent.tool_submission"]["status"] == "not_applicable"


@pytest.mark.parametrize(
    "damage",
    [
        "<!-- '�' -->",
        "<script>document.modelCon�ext.registerTool()</script>",
        '<script type=application/json>"�"</script>',
        "<form toolna�e=q tooldescription=Find></form>",
        '<link rel="agent-card" href="/�">',
    ],
)
async def test_verified_placeholder_does_not_excuse_separate_damage(
    replay: tuple[ModuleType, dict[str, Any], dict[str, Any]], damage: str
) -> None:
    module, _, receipt = replay
    html = '<script>const fallback="�";</script>' + damage
    receipt.update(text=html, sha256=hashlib.sha256(html.encode()).hexdigest())
    page = await module.sources.saved_page(receipt)
    assert agent_capabilities(html, page.headers, source=page)["html_incomplete"]


async def test_verified_placeholder_keeps_actual_positive_cues(
    replay: tuple[ModuleType, dict[str, Any], dict[str, Any]],
) -> None:
    module, _, receipt = replay
    html = (
        '<script>const fallback="�"; navigator.modelContext.registerTool({})</script>'
        '<form toolname="findItem" tooldescription="Search here"></form>'
    )
    receipt.update(text=html, sha256=hashlib.sha256(html.encode()).hexdigest())
    page = await module.sources.saved_page(receipt)
    result = agent_capabilities(html, page.headers, source=page)
    assert not result["html_incomplete"]
    assert result["webmcp_reference"] and result["form_capabilities"] == {"search": 1}


async def test_saved_decoder_page_has_no_webmcp_declarations_when_available(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    root = Path(__file__).resolve().parents[1]
    path = root / "data/validation/crux-indicators/recovery/www.dailymotion.com.json.gz"
    if not path.is_file():
        pytest.skip("private recovery sample not available")
    monkeypatch.syspath_prepend(str(root))
    module = import_module("scripts.pilot_declarations")
    with gzip.open(path) as stream:
        visit = module.sources._visit(json.load(stream)["visits"][-1], "recovery")
    page = await module.sources.saved_page(visit["requests"][-1])
    assert page.evidence.content_sha256 == (
        "6968cbe4cb629130cdda7108265368c557bdc851ed96cdfdbec7dcaca0d752f1"
    )
    # Verify the negative labels independently, without using the HTML parser.
    body = page.body.lower()
    assert b"<script" in body and b"<form" not in body and b"modelcontext" not in body
    row = await module.matrix.domain_row(
        dict(host=visit["host"], domain="dailymotion.com", review_status="v2"),
        previous=visit,
        browser=None,
    )
    for key in ("agent.webmcp_forms", "agent.webmcp_reference"):
        assert row["cells"][key] == {"status": "no_evidence"}


async def test_offline_replay_preserves_original_and_never_splices_a_new_visit(
    replay: tuple[ModuleType, dict[str, Any], dict[str, Any]],
) -> None:
    module, row, _ = replay
    targets = {"a.org": {"host": "a.org"}}
    before = deepcopy(row["project"])
    newer = dict(row, followup=dict(measurement=before))
    assert not await module.rescore([newer], targets) and "declaration_replay" not in newer
    assert await module.rescore([row], targets) == dict.fromkeys(module.FIELDS, 1)
    assert row["project"] == before and row["ever_measured"] == sorted(module.FIELDS)
    result = row["declaration_replay"]
    assert all(result[k] == before[k] for k in ("at", "host", "html_sha256"))
    assert {v["status"] for v in result["cells"].values()} == {"no_evidence"}


@pytest.mark.parametrize("key", ["url", "at", "sha256", "text"])
async def test_no_replay_with_changed_identity_or_bytes(
    replay: tuple[ModuleType, dict[str, Any], dict[str, Any]],
    key: str,
) -> None:
    module, row, receipt = replay
    receipt[key] = "changed"
    with pytest.raises(ValueError, match=r"does not match|cannot be verified"):
        await module.rescore([row], {"a.org": {"host": "a.org"}})
    assert "declaration_replay" not in row


async def test_article_replay_stays_with_selected_page(
    replay: tuple[ModuleType, dict[str, Any], dict[str, Any]], monkeypatch: pytest.MonkeyPatch
) -> None:
    module, row, receipt = replay
    key = module.ARTICLE
    text = "<article><p>Only a preview.</p></article>"
    receipt.update(
        url="https://a.org/story", text=text, sha256=hashlib.sha256(text.encode()).hexdigest()
    )
    record = row["project"]
    record["cells"][key] = dict(status="unknown", source="work")
    record["work"] = dict(
        host="a.org", page_outcome="html", at=receipt["at"], html_sha256=receipt["sha256"]
    )
    monkeypatch.setattr(
        module.matrix.pilot_followup, "load_results", lambda: {"a.org": {"work": receipt}}
    )
    before = deepcopy(record)
    assert await module.articles([dict(row, followup={"measurement": before})]) == 0
    assert await module.articles([row]) == 1 and row["ever_measured"] == [key]
    assert row["article_replay"]["cell"]["value"]["prose"] == "short"
    assert record == before
    for changed in ({"at": "later"}, {"url": "https://other.org/story"}, {"text": "edited"}):
        original = receipt.copy()
        receipt.update(changed)
        with pytest.raises(ValueError, match=r"does not match|cannot be verified"):
            await module.articles([row])
        receipt.update(original)


async def test_product_withdrawal_corrects_current_and_ever_without_rewriting_the_receipt(
    replay: tuple[ModuleType, dict[str, Any], dict[str, Any]], monkeypatch: pytest.MonkeyPatch
) -> None:
    module, row, receipt = replay
    url = "https://a.org/listing"
    html = (
        f'<head><meta property="og:url" content="{url}">'
        '<meta property="og:type" content="product"></head>'
        "<article><p>Listing details.</p><p>Sign in to continue reading.</p></article>"
    )
    receipt.update(url=url, text=html, sha256=hashlib.sha256(html.encode()).hexdigest())
    work = dict(host="a.org", page_outcome="html", at=receipt["at"], html_sha256=receipt["sha256"])
    row["project"]["work"] = work
    row["project"]["cells"][module.ARTICLE] = dict(status="observed", source="work")
    row["ever_measured"] = [module.ARTICLE, "human.login_required"]
    frozen = deepcopy(row["project"])
    monkeypatch.setattr(
        module.matrix.pilot_followup, "load_results", lambda: {"a.org": {"work": receipt}}
    )
    assert await module.articles([row]) == 0
    result = module.verified_article(row)
    assert result["status"] == "unknown" and result["reason"] == "product_not_article"
    assert result["value"]["notice"] == "sign_in" and result["value"]["characters"] is None
    assert row["ever_measured"] == ["human.login_required"] and row["project"] == frozen
    for key, changed in (("host", "another.org"), ("at", "later"), ("html_sha256", "other")):
        bad = dict(row, article_replay={**row["article_replay"], key: changed})
        with pytest.raises(ValueError, match="mismatched article"):
            module.verified_article(bad)
    with pytest.raises(ValueError, match="mismatched article"):
        module.verified_article(dict(row, followup={"measurement": frozen}))
    result["reason"] = "unsupported"
    with pytest.raises(ValueError, match="mismatched article"):
        module.verified_article(row)


async def test_discovery_replay_never_promotes_missing_prerequisites_or_overwrites_results(
    replay: tuple[ModuleType, dict[str, Any], dict[str, Any]],
) -> None:
    module, row, receipt = replay
    receipt["headers"]["link"] = "</style.css>; rel=preload;, </doc>; rel=help"
    cells = row["project"]["cells"]
    cells.update({k: dict(status="unknown") for k in module.DISCOVERY})
    cells["agent.mcp"] = dict(status="observed", value=1)
    await module.rescore([row], {"a.org": {"host": "a.org"}})
    new = row["declaration_replay"]["cells"]
    assert new["agent.access_declarations"] == {"status": "no_evidence"}
    assert "agent.mcp" not in new
    assert new["agent.openapi"]["status"] == "no_evidence"
    for key, reason in module.ABSENT.items():
        assert new[key] == dict(status="not_applicable", reason=reason)
        assert key not in row["ever_measured"]
    assert not any(k in new for k in ("agent.webmcp_runtime", "agent.tool_capabilities"))


async def test_broken_header_cannot_prove_absence(
    replay: tuple[ModuleType, dict[str, Any], dict[str, Any]],
) -> None:
    module, row, receipt = replay
    receipt["headers"]["link"] = "</style.css>; rel=preload, </broken"
    row["project"]["cells"] = {k: dict(status="unknown") for k in module.DISCOVERY}
    await module.rescore([row], {"a.org": {"host": "a.org"}})
    new = row["declaration_replay"]["cells"]
    assert set(new) == {"agent.webmcp_forms", "agent.webmcp_reference", "agent.tool_submission"}


@pytest.mark.parametrize("chars", [0, 49, 50])
async def test_only_substantial_source_text_can_resolve_an_ambiguous_page(
    replay: tuple[ModuleType, dict[str, Any], dict[str, Any]],
    chars: int,
) -> None:
    module, row, receipt = replay
    body = "<svg><path></svg><p>" + "a" * chars + "</p>"
    digest = hashlib.sha256(body.encode()).hexdigest()
    receipt.update(text=body, sha256=digest)
    row["project"]["html_sha256"] = digest
    row["project"]["cells"] = {module.SOURCE: dict(status="unknown", reason="ambiguous_text")}
    await module.rescore([row], {"a.org": {"host": "a.org"}})
    if chars < 50:
        assert "declaration_replay" not in row
    else:
        assert row["declaration_replay"]["cells"][module.SOURCE] == dict(
            status="observed", value="static_text"
        )
