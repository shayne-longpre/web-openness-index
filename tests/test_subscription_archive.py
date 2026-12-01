"""A projection of historical publisher declarations, never an original-page or live test."""

import json
from pathlib import Path

import httpx
import pytest

from web_openness.config import ScanConfig
from web_openness.pipeline import Scanner
from web_openness.probes import HomepageProbe, PageSignalsProbe, RobotsProbe
from web_openness.work_declarations import work_declarations

ARCHIVE_PATH = Path(__file__).resolve().parents[1] / "validation/subscription-archive-extracts.json"
ARCHIVE = json.loads(ARCHIVE_PATH.read_text())


@pytest.mark.parametrize("record", ARCHIVE["records"], ids=lambda item: item["case"])
async def test_historical_work_projection_through_scanner(record: dict[str, str | bool]) -> None:
    page = record["source_page"]
    assert isinstance(page, str)
    node = {
        "@context": "https://schema.org",
        "@type": record["work_type"],
        "name": record["name"],
        "requiresSubscription": record["value"],
    }
    visited = []

    def respond(request: httpx.Request) -> httpx.Response:
        visited.append(str(request.url))
        if request.url.path == "/robots.txt":
            return httpx.Response(200, text="User-agent: *\nAllow: /")
        assert str(request.url) == page
        return httpx.Response(
            200,
            headers={"content-type": "text/html"},
            text=f'<script type="application/ld+json">{json.dumps(node)}</script>',
        )

    snapshot = await Scanner(
        ScanConfig(page_mode=True, request_delay_seconds=0, politeness_db_path=None),
        probes=(RobotsProbe(), HomepageProbe(), PageSignalsProbe()),
        transport=httpx.MockTransport(respond),
    ).scan(page)
    observed = snapshot.observations["economic.subscription_required"]
    assert len(visited) == 2
    assert observed.outcome.value == "observed"
    assert observed.value is record["expected_value"]
    assert [e.source_url for e in observed.evidence] == [page]


@pytest.mark.parametrize(
    ("properties", "values", "unrecognized"),
    [
        ({}, [], False),
        ({"distribution": {"@type": "DataDownload", "requiresSubscription": True}}, [], False),
        ({"requiresSubscription": {"@id": "http://schema.org/True"}}, [True], False),
        ({"requiresSubscription": ["https://schema.org/False", True]}, [False, True], False),
        ({"requiresSubscription": "https://example.org/False"}, [], True),
        ({"requiresSubscription": "https://schema.org/False#different"}, [], True),
        ({"requiresSubscription": {"@id": "true"}}, [], True),
        ({"requiresSubscription": {"@id": "https://schema.org/True", "name": "other"}}, [], True),
    ],
)
def test_only_accept_exact_boolean_identifiers_on_the_selected_work(
    properties: dict[str, object], values: list[bool], unrecognized: bool
) -> None:
    findings = work_declarations(
        [json.dumps({"@type": "Dataset", **properties})], "https://x.test/"
    )
    assert findings.requires_subscription == values
    assert findings.subscription_unrecognized is unrecognized
