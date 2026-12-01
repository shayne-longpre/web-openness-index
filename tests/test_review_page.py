"""The offline review must agree with the registry and work without network access."""

import json
import os
import re
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(
    os.getenv("WOI_BROWSER_TESTS") != "1", reason="opt-in local Chromium"
)
ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize("width", [1440, 390])
def test_readable_progress_and_filters(width: int) -> None:
    from playwright.sync_api import sync_playwright

    guide = json.loads((ROOT / "docs/signal-guide.json").read_text())
    registry = (ROOT / "docs/signals.md").read_text()
    complete = set(re.findall(r"^\| `([^`]+)` \|.*\| Ready \|$", registry, re.MULTILINE))
    with sync_playwright() as runtime:
        browser = runtime.chromium.launch()
        page = browser.new_page(viewport={"width": width, "height": 1000})
        errors: list[str] = []
        requests: list[str] = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.on("request", lambda request: requests.append(request.url))
        page.route("https://**/*", lambda route: route.abort())
        page.route("http://**/*", lambda route: route.abort())
        page.goto((ROOT / "docs/web-openness-review.html").as_uri())
        rows = page.locator("#catalog-table tbody tr")
        assert set(rows.evaluate_all("rows => rows.map(row => row.dataset.key)")) == set(
            guide["fields"]
        )
        assert page.locator(".stats strong").all_text_contents() == [
            str(len(guide["fields"])),
            str(len(re.findall(r"^\| `[^`]+` \|.*\| Y \| Y \|", registry, re.MULTILINE))),
            str(len(complete)),
        ]
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        missing_anchors = page.locator('a[href^="#"]').evaluate_all(
            "links => links.map(a => a.hash.slice(1)).filter(id => !document.getElementById(id))"
        )
        assert missing_anchors == []
        ids = page.locator("[id]").evaluate_all("nodes => nodes.map(node => node.id)")
        assert len(ids) == len(set(ids)), "each section must have a unique link target"
        for row in rows.all():
            key = row.get_attribute("data-key")
            assert key is not None
            assert row.locator("summary").inner_text() == guide["fields"][key]["label"]
            assert row.locator("td").nth(2).inner_text() == guide["fields"][key]["answers"]

        page.locator("#signal-stage").select_option("Complete")
        visible = page.locator("#catalog-table tbody tr:not([hidden])")
        assert set(visible.evaluate_all("rows => rows.map(row => row.dataset.key)")) == complete
        page.locator("#signal-access").select_option("ai-training")
        expected = {key for key in complete if "ai-training" in guide["fields"][key]["access"]}
        assert set(visible.evaluate_all("rows => rows.map(row => row.dataset.key)")) == expected
        page.locator("#signal-search").fill("not-a-real-field")
        assert page.locator("#empty-state").is_visible()
        page.get_by_role("button", name="Clear filters").click()
        assert visible.count() == len(guide["fields"])
        assert not page.locator("#empty-state").is_visible()

        # Native disclosure works with a keyboard; document links reveal their parents.
        first = rows.first.locator("summary")
        first.focus()
        page.keyboard.press("Enter")
        assert rows.first.locator("details").get_attribute("open") is not None
        page.locator('a[href="#latest--which-websites-and-why"]').click()
        assert page.locator("#latest").get_attribute("open") is not None
        assert page.locator("#latest--which-websites-and-why").is_visible()
        assert not errors
        assert all(url.startswith("file:") for url in requests)
        browser.close()
