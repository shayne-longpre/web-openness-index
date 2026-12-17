import importlib
import json
from datetime import date
from pathlib import Path
from urllib.parse import urlsplit

import pytest

from web_openness.domains import registrable_domain

ROOT = Path(__file__).resolve().parents[1]


def test_publisher_offers_have_sources_and_never_label_a_work_by_domain(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.syspath_prepend(str(ROOT / "scripts"))
    tool = importlib.import_module("publisher_offers")
    records = json.loads(tool.REFERENCES.read_bytes())
    for host, record in records.items():
        assert registrable_domain(urlsplit(record["source"]).hostname or "") == registrable_domain(
            host
        )
        assert date.fromisoformat(record["reviewed"])
        assert (
            set(record["tiers"]) <= {"free", "paid", "no_subscription_required"} and record["scope"]
        )
        for url, work in record.get("works", {}).items():
            assert urlsplit(url).hostname == urlsplit(work["source"]).hostname == host
            assert date.fromisoformat(work["labeled"]) <= date.fromisoformat(record["reviewed"])
            assert work["tier"] in record["tiers"] and work["series"]
            assert tool.lookup(records, url + "#intro")["work"] == work
            assert tool.lookup(records, url + "?edition=other")["work"] is None
    result = tool.lookup(records, "https://stratechery.com/an-unlabeled-article/")
    assert result["publisher"]["tiers"] == ["free", "paid"] and result["work"] is None
    assert tool.lookup(records, "https://other.stratechery.com/") == {
        "publisher": None,
        "work": None,
    }
    assert tool.lookup(records, "https://synoptikon.com/")["publisher"]["tiers"] == ["free"]
    assert tool.lookup(records, "https://www.sbs.com.au/ondemand/film")["publisher"]["tiers"] == [
        "free"
    ]
    assert tool.lookup(records, "https://www.sbs.com.au/ondemand-news")["publisher"] is None
    assert tool.lookup(records, "https://www.sbs.com.au/news/article")["publisher"] is None
    assert tool.lookup(records, "https://www.propublica.org/")["publisher"]["tiers"] == [
        "no_subscription_required"
    ]
    with pytest.raises(ValueError):
        tool.lookup(records, "https://stratechery.com@other.example/")
