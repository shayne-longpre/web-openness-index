"""A policy comparison is not a visit to the selected work."""

import hashlib
from copy import deepcopy
from importlib import import_module
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

HOST = "example.org"
HOME = "https://example.org/"
TARGETS = {HOST: dict(host=HOST, url=HOME, review_status="eligible")}
Replay = tuple[ModuleType, dict[str, Any], dict[str, Any]]


def digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


@pytest.fixture
def replay(monkeypatch: pytest.MonkeyPatch) -> Replay:
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1]))
    module = import_module("scripts.pilot_link_replay")

    def receipt(url: str, text: str, media: str, second: int) -> dict[str, Any]:
        return dict(
            url=url,
            text=text,
            headers={"content-type": media},
            status=200,
            sha256=digest(text),
            at=f"2026-12-19T12:00:{second:02}+00:00",
            truncated=False,
            error=None,
            cookie_names=[],
            robots_tags=[],
        )

    rules = receipt(HOME + "robots.txt", "User-agent: *\nDisallow: /products/\n", "text/plain", 0)
    page = receipt(HOME, '<a href="/products/blue">Details</a>', "text/html", 13)
    visit = dict(host=HOST, source="crux-wave-1", requests=[rules, page])
    monkeypatch.setattr(module.sources, "primary", lambda t: visit)
    original = dict(
        sample=HOST,
        host=HOST,
        at=page["at"],
        source=visit["source"],
        html_sha256=page["sha256"],
        rules_known=True,
        rules_status=200,
        rules_outcome="parsed",
        page_status=200,
        page_outcome="html",
        cells={
            module.KEY: dict(status="not_applicable", reason="no_eligible_static_link"),
            "human.source_text": dict(status="observed", value="static_text"),
        },
    )
    return module, dict(sample=HOST, project=original, ever_measured=[]), visit


async def test_denied_path_is_compared_without_changing_the_original(replay: Replay) -> None:
    module, row, visit = replay
    before = deepcopy(row["project"])
    assert await module.rescore([row], TARGETS) == {"not_applicable": 1}
    assert row["project"] == before and row["ever_measured"] == [module.KEY]
    result = row["link_replay"]
    assert result["candidate_sha256"] == digest(HOME + "products/blue")
    assert result["landing_sha256"] == digest(HOME)
    assert result["rules_sha256"] == visit["requests"][0]["sha256"]
    assert result["kind"] == "product" and HOME not in str(result)
    observed = module.verified_cell(row)["value"]
    assert observed["comparison_only"] and not observed["permitted_for_study"]
    assert observed["new_exclusions"] and not observed["lifted_exclusions"]
    for field in ("source", "host", "sample", "at", "html_sha256"):
        changed = dict(row, project={**before, field: "other"})
        with pytest.raises(ValueError, match="mismatched"):
            module.verified_cell(changed)


async def test_exact_redirect_chain_and_unknown_static_prose(replay: Replay) -> None:
    module, row, visit = replay
    m = row["project"]
    m["cells"][module.KEY] = dict(status="unknown", reason="insufficient_static_content")
    m["cells"]["human.source_text"]["value"] = "short"
    m["redirect_statuses"] = [302]
    visit["redirects"] = [
        dict(url=HOME, status=302, at="2026-12-19T12:00:05+00:00", safe_redirect=HOME + "en/")
    ]
    visit["requests"][1]["url"] = HOME + "en/"
    assert await module.rescore([row], TARGETS) == {"unknown": 1}
    assert row["link_replay"]["landing_sha256"] == digest(HOME + "en/")
    visit["redirects"][0]["safe_redirect"] = HOME + "fr/"
    with pytest.raises(ValueError, match="landing"):
        await module.rescore([row], TARGETS)


@pytest.mark.parametrize(
    ("index", "key", "value"),
    [
        (0, "url", "https://other.org/robots.txt"),
        (0, "at", "2026-12-18T12:00:00+00:00"),
        (0, "at", "2026-12-19T12:00:14+00:00"),
        (0, "text", "User-agent: *\nAllow: /"),
        (1, "at", "2026-12-19T12:00:15+00:00"),
        (1, "url", HOME + "new"),
        (1, "text", "Edited HTML"),
        (1, "sha256", "changed"),
    ],
)
async def test_reject_altered_receipts(replay: Replay, index: int, key: str, value: str) -> None:
    module, row, visit = replay
    visit["requests"][index][key] = value
    with pytest.raises(ValueError, match=r"does not match|cannot be verified|landing"):
        await module.rescore([row], TARGETS)
    assert "link_replay" not in row


async def test_never_replace_selected_work_followups_or_restrictions(replay: Replay) -> None:
    module, row, visit = replay
    m = row["project"]
    variants = [
        dict(row, followup={"measurement": m}),
        dict(row, project=dict(m, work={"at": m["at"]})),
        dict(row, project=dict(m, selection={"version": 2, "selection": "selected"})),
        *(
            dict(row, project=dict(m, cells={module.KEY: dict(status=status)}))
            for status in ("observed", "restricted")
        ),
    ]
    assert not await module.rescore(variants, {})
    visit["requests"][1]["robots_tags"] = ["nofollow"]
    assert not await module.rescore([row], TARGETS)
    assert "link_replay" not in row


async def test_old_draw_must_reproduce_the_original_gap(replay: Replay) -> None:
    module, row, visit = replay
    html = '<article><a href="/story" rel="bookmark">News</a></article>'
    visit["requests"][1].update(text=html, sha256=digest(html))
    row["project"]["html_sha256"] = digest(html)
    with pytest.raises(ValueError, match="original work choice changed"):
        await module.rescore([row], TARGETS)
