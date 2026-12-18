"""The sample unit, the website visited and its exposure weight are distinct."""

import sqlite3
from collections import Counter
from contextlib import closing
from math import inf, nan
from typing import Any

import pytest

from web_openness.site_catalog import _SCHEMA, add_site
from web_openness.study import Target, domain_of, domain_scores, draw, exposure, summarize


def test_domain_rollup_uses_a_real_host_and_excludes_the_whole_conflicted_unit() -> None:
    with closing(sqlite3.connect(":memory:")) as db:
        db.executescript(_SCHEMA)
        db.executemany("INSERT INTO source VALUES(?,?,?)", [(s, "url", "hash") for s in ("a", "b")])
        rows = [
            ("www.example.co.uk", "c4_tokens", 5, "a"),
            ("www.example.co.uk", "c4_tokens", 5, "b"),  # Duplicate, not another five.
            ("api.example.co.uk", "c4_tokens", 5, "a"),
            ("www.example.co.uk", "tranco", 3, "a"),
            ("api.example.co.uk", "tranco", 4, "a"),
            ("example.org", "c4_tokens", 900, "a"),
            ("docs.example.org", "c4_tokens", 1, "a"),
            ("docs.example.org", "c4_tokens", 2, "b"),  # Even a small sibling matters.
            ("example.org", "tranco", 6, "a"),
            ("github.io", "c4_tokens", 0, "a"),
            ("a.github.io", "c4_tokens", 8, "a"),
            ("docs.a.github.io", "c4_tokens", 3, "a"),
            ("b.github.io", "c4_tokens", 2, "a"),
        ]
        for host in {r[0] for r in rows} | {"missing.net"}:
            assert add_site(db, host, "a", "1") == host
        db.executemany("INSERT INTO measure VALUES(?,?,?,?,'1')", rows)
        assert domain_scores(db, "c4_tokens") == {
            "example.co.uk": ("api.example.co.uk", 10),
            "github.io": ("github.io", 0),
            "a.github.io": ("a.github.io", 11),
            "b.github.io": ("b.github.io", 2),
        }
        assert domain_scores(db, "tranco") == {
            "example.co.uk": ("www.example.co.uk", 3),
            "example.org": ("example.org", 6),
        }
        assert domain_scores(db, "dolma3_docs") == {}
        with pytest.raises(ValueError):
            domain_scores(db, "unlisted")


def test_domain_key_respects_private_suffixes_and_idna() -> None:
    assert domain_of("Docs.Site.GitHub.IO.") == "site.github.io"
    assert domain_of("github.io") == "github.io"
    assert domain_of("www.Bücher.de") == "xn--bcher-kva.de"
    for invalid in ("localhost", "192.0.2.1", "https://example.org/x"):
        with pytest.raises(ValueError):
            domain_of(invalid)


@pytest.mark.parametrize("metric", ["visits", "c4_tokens", "tranco"])
def test_top_is_a_census_of_its_prefix_not_a_weighted_draw(metric: str) -> None:
    scores = {
        "b.org": ("www.b.org", 7),
        "a.org": ("www.a.org", 7),
        "c.org": ("c.org", 1),
    }
    top = draw(scores, metric=metric, size=2, seed="v1", design="top")
    expected = ["c.org", "a.org"] if metric == "tranco" else ["a.org", "b.org"]
    assert top == [Target(scores[d][0], d, "top", 1, scores[d][1]) for d in expected]


def test_scale_up_keeps_domains_in_order_but_recomputes_inclusion_probabilities() -> None:
    # Non-census tail even at 100k. Input order is the reverse of popularity.
    scores = {f"d{i}.org": (f"www.d{i}.org", i) for i in range(110_000, 0, -1)}
    bands = ("1-1000", "1001-10000", "10001+")
    populations = dict(zip(bands, (1_000, 9_000, 100_000), strict=True))
    prefix: list[str] = []
    for size, allocation in (
        (1_000, (334, 333, 333)),
        (10_000, (1_000, 4_500, 4_500)),
        (100_000, (1_000, 9_000, 90_000)),
    ):
        targets = draw(scores, metric="tranco", size=size, seed="fixed", design="stratified")
        domains = [t.domain for t in targets]
        assert len(set(domains)) == len(domains) == size
        assert domains[: len(prefix)] == prefix
        prefix = domains
        counts = Counter(t.stratum for t in targets)
        assert counts == dict(zip(bands, allocation, strict=True))
        for t in targets:
            assert (t.host, t.score) == scores[t.domain]
            assert t.stratum == bands[(t.score > 1000) + (t.score > 10_000)]
            assert t.probability == counts[t.stratum] / populations[t.stratum]
        assert sum(1 / t.probability for t in targets) == pytest.approx(len(scores))


def test_sparse_band_is_exhausted_and_seed_is_reproducible() -> None:
    frame = {f"d{i}.org": (f"d{i}.org", i) for i in range(1_001)}
    a = draw(frame, metric="visits", design="stratified", seed="v1", size=5)
    reverse = dict(reversed(frame.items()))
    assert draw(reverse, metric="visits", design="stratified", seed="v1", size=5) == a
    assert draw(frame, metric="visits", design="stratified", seed="v2", size=5) != a
    assert a[1] == Target("d0.org", "d0.org", "1001-10000", 1, 0)
    assert [t.probability for t in a] == [0.004, 1, 0.004, 0.004, 0.004]
    with pytest.raises(ValueError):
        draw(frame, metric="visits", design="stratified", seed="v1", size=1)
    for size in (0, 1_002):
        with pytest.raises(ValueError):
            draw(frame, metric="visits", design="top", seed="v1", size=size)
    with pytest.raises(ValueError):
        draw(frame, metric="visits", design="top", seed="  ", size=10)


def test_equal_rank_proxy_and_observed_exposures_are_not_interchangeable() -> None:
    assert exposure("equal", None) == 1
    assert exposure("tranco", 4) == 0.5
    for metric in ("visits", "dolma3_docs", "rf_tokens"):
        assert exposure(metric, 0) == 0
        assert exposure(metric, 42) == 42
        assert exposure(metric, None) is None
    for key, score in (("tranco", 0), ("tranco", -1), ("visits", -1), ("bogus", 2)):
        with pytest.raises(ValueError):
            exposure(key, score)


def test_weighted_bounds_exclude_missing_exposure_but_not_unknown_outcomes() -> None:
    # Exposure / probability gives 12 yes, 8 no and 8 unknown, not one vote each.
    assert summarize(
        [(True, 3, 0.25), (False, 4, 0.5), (None, 2, 0.25), (True, 0, 1), (False, None, 1)]
    ) == {
        "units": 5,
        "observed": 2,
        "missing_weight": 1,
        "zero_weight": 1,
        "share": 12 / 20,
        "observed_mass": 20 / 28,
        "if_unknown_no": 12 / 28,
        "if_unknown_yes": 20 / 28,
    }
    unknown = summarize([(None, 4, 1)])
    assert unknown["share"] is None and unknown["observed_mass"] == 0
    assert (unknown["if_unknown_no"], unknown["if_unknown_yes"]) == (0, 1)
    no_mass = summarize([(True, None, 1), (False, 0, 1)])
    for field in ("share", "observed_mass", "if_unknown_no", "if_unknown_yes"):
        assert no_mass[field] is None and summarize([])[field] is None


def test_invalid_values_cannot_silently_become_positive_or_nonfinite_shares() -> None:
    for invalid in (-1, nan, inf):
        with pytest.raises(ValueError):
            summarize([(True, invalid, 1)])
    for p in (0, -1, 1.2, nan, inf, 1e-320):
        with pytest.raises(ValueError):
            summarize([(True, 1, p)])
    with pytest.raises(ValueError):
        summarize([(False, 1e308, 1), (True, 1e308, 1)])
    raw: Any = "no"
    with pytest.raises(ValueError):
        summarize([(raw, 1, 1)])
