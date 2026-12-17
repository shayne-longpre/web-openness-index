"""The editorial index covers the registry without redefining what probes measure."""

import json
import sys
from pathlib import Path

import pytest

from web_openness.signals import SIGNAL_KEYS

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts import atlas_sections as sections  # noqa: E402


def test_every_field_has_one_question_and_one_independent_importance() -> None:
    guide = json.loads((ROOT / "docs/signal-guide.json").read_text())["fields"]
    placements = sections.field_placements(guide)
    assert set(placements) == set(SIGNAL_KEYS)
    assert list(dict.fromkeys(p["section"] for p in placements.values())) == list(sections.SECTIONS)
    assert {p["importance"] for p in placements.values()} == set(sections.IMPORTANCE)
    for key, placement in placements.items():
        assert set(placement) == {"section", "subcategory", "importance"}
        assert not (placement.keys() & guide[key].keys())
        assert placement["subcategory"]
    # Guide order does not influence editorial order.
    assert list(sections.field_placements(reversed(guide))) == list(placements)


def test_question_not_collector_prefix_decides_primary_home() -> None:
    placements = sections.field_placements(SIGNAL_KEYS)
    for key, section in (
        ("economic.subscription_required", "Human Access"),
        ("metadata.sitemap_exists", "Crawler Access"),
        ("economic.api_pricing", "Agent & Machine Access"),
        ("legal.ai_restrictions", "Policy & Reuse"),
        ("infrastructure.cache_headers", "Preservation"),
        ("metadata.generator", "Technical Context"),
    ):
        assert placements[key]["section"] == section
    # A limited paywall hint addresses a core question; a well-validated
    # protocol detail still provides context. Neither label asserts confidence.
    assert placements["human.paywall_detected"]["importance"] == "Core"
    assert placements["infrastructure.http3_advertised"]["importance"] == "Context"


def test_registry_drift_and_ambiguous_placement_fail_loudly(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    keys = list(SIGNAL_KEYS)
    with pytest.raises(ValueError, match=r"unassigned=.*new_probe"):
        sections.field_placements([*keys, "new_probe"])
    with pytest.raises(ValueError, match=f"not in registry=.*{keys[0]}"):
        sections.field_placements(keys[1:])
    with pytest.raises(ValueError, match="Duplicate registry fields"):
        sections.field_placements([*keys, keys[0]])
    groups = sections._GROUPS["Human Access"]
    monkeypatch.setitem(sections._GROUPS, "Human Access", (*groups, groups[0]))
    with pytest.raises(ValueError, match="Duplicate Atlas placement"):
        sections.field_placements(keys)
