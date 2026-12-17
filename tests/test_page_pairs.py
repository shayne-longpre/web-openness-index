"""The Atlas compares observations on one URL; never fill a gap from another page."""

import json
import sys
from pathlib import Path
from urllib.parse import urlsplit

from web_openness.probes.access_rules import PANEL

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts import replay_page_pairs as pairs  # noqa: E402

RECORD = json.loads(pairs.OUTPUT.read_text())
PAGES = {p["source"].split("/")[-1]: p for p in RECORD["pages"]}


def test_page_comparison_keeps_units_distinct() -> None:
    assert RECORD["live_requests"] == 0
    assert len(PAGES) == len(RECORD["pages"]) == len({p["url"] for p in PAGES.values()}) == 30
    assert len({urlsplit(p["url"]).hostname for p in PAGES.values()}) == 22
    assert RECORD["purposes"] == {k: list(v) for k, v in PANEL.items()}
    assert [p["source"] for p in PAGES.values()] == list(pairs.selected())
    for page in PAGES.values():
        assert page["rules_at"] <= page["at"]
        assert not urlsplit(page["url"]).query
        assert set(page["denied"]) <= {name for names in PANEL.values() for name in names}
        assert (page["status"] == 200) == (page["pay"] is not None)
        assert (page["status"] == 200) == (page["links"] is not None)
    assert PAGES["course-challenge"]["challenge"]["provider"] == "cloudflare"
    assert PAGES["http-auth"]["login"] is True
    assert PAGES["http-payment"]["pay"] is None
    assert PAGES["fixture-429-go"]["status"] == 429
    paid, free = PAGES["new-scientist-paid"], PAGES["new-scientist-free"]
    assert paid["pay"] == ["jsonld:isAccessibleForFree=false"] and not free["pay"]
    assert paid["subscription"] is None and free["subscription"] is None
    assert paid["denied"] == free["denied"] and len(paid["denied"]) == 8
    assert not PAGES["kasada-html"]["denied"]
    assert PAGES["kasada-html"]["preferences"]["ai-train"] == ["no"]
    assert PAGES["gtm-directory-policy"]["denied"] == list(PANEL["ai_training"])
    assert PAGES["gtm-directory-policy"]["mcp"] == 1


def test_machine_counts_are_backed_by_the_separate_destination_trial() -> None:
    records = ROOT / "validation"
    trial = json.loads((records / "results-2026-12-16-machine-followup.json").read_text())
    inputs = json.loads((records / "inputs-machine-followup.json").read_text())
    for row in trial["results"]:
        name = row["case"].removeprefix("machine-")
        page = PAGES[name]
        assert page["sha256"] == inputs[name]["sha256"]
        if row["signal"] == "agent.interface_links":
            assert page["links"] == row["same_site_count"]
        else:
            key = "mcp" if row["signal"] == "agent.mcp" else "cards"
            assert page[key] == len(row["actual_value"])


async def test_replay_every_available_original() -> None:
    for row in PAGES.values():
        if (ROOT / "data/validation" / (row["source"] + "-inputs.json")).is_file():
            assert await pairs.compare(row["source"]) == row
