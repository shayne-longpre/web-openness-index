import importlib
from pathlib import Path

import pytest


def test_archive_leads_require_a_work_property_and_same_page_object(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "scripts"))
    tool = importlib.import_module("find_subscription_leads")
    schema = "https://schema.org/"
    records = []
    for url, subject, predicate, obj in [
        ("a.test/one", "_:v", "type", "<https://schema.org/VideoObject>"),
        ("a.test/one", "_:v", "requiresSubscription", "_:p"),
        ("a.test/one", "_:p", "type", "<https://schema.org/MediaSubscription>"),
        ("a.test/two", "_:v", "type", "<https://schema.org/VideoObject>"),
        ("a.test/two", "_:v", "requiresSubscription", '"true"'),
        ("b.test/one", "_:v", "type", "<https://schema.org/VideoObject>"),
        ("b.test/one", "_:v", "requiresSubscription", "_:p"),
        ("b.test/two", "_:p", "type", "<https://schema.org/MediaSubscription>"),
        ("c.test/one", "_:v", "type", "<https://schema.org/VideoObject>"),
        ("c.test/one", "_:v", "requiresSubscription", '"false"'),
        ("c.test/one", "_:action", "type", "<https://schema.org/ActionAccessSpecification>"),
        ("c.test/one", "_:action", "requiresSubscription", '"true"'),
        ("d.test/one", "_:v", "type", "<http://schema.org/AudioObject>"),
        (
            "d.test/one",
            "_:v",
            "requiresSubscription",
            '"true"^^<http://www.w3.org/2001/XMLSchema#boolean>',
        ),
    ]:
        prop = tool.RDF_TYPE if predicate == "type" else f"<{schema}{predicate}>"
        records.append(f"{subject} {prop} {obj} <https://{url}> .")
    assert list(tool.find(records)) == [
        {"url": "https://a.test/one", "work_type": "VideoObject", "declaration": "plan"},
        {"url": "https://d.test/one", "work_type": "AudioObject", "declaration": "true"},
    ]
