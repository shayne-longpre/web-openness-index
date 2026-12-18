"""Offline sampling. A ranked domain is the unit; the host is the observation target."""

import sqlite3
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass
from itertools import islice, zip_longest
from math import isfinite, sqrt

from web_openness.domains import canonical_hostname, registrable_domain, suffix_apex
from web_openness.frame import selection_key
from web_openness.site_catalog import METRICS


def domain_of(host: str) -> str:
    name = canonical_hostname(host)
    return name if suffix_apex(name) else registrable_domain(name)


@dataclass(frozen=True)
class Target:
    host: str
    domain: str
    stratum: str
    probability: float
    score: int


def domain_scores(db: sqlite3.Connection, metric: str) -> dict[str, tuple[str, int]]:
    """Sum observed hosts only. Don't silently discard conflicting contributors."""
    if metric not in METRICS:
        raise ValueError("unknown metric")
    rank = metric == "tranco"
    aggregate, order = ("min", "asc") if rank else ("sum", "desc")
    rows = db.execute(
        f"""
        WITH counts AS (
          SELECT coalesce(parent,host) domain, host, min(value) v, min(value)!=max(value) conflict
          FROM measure JOIN site USING(host) WHERE metric=? GROUP BY host
        ), totals AS (
          SELECT domain, host, {aggregate}(v) OVER (PARTITION BY domain) score,
                 max(conflict) OVER (PARTITION BY domain) ambiguous,
                 row_number() OVER (PARTITION BY domain ORDER BY v {order},host) position
          FROM counts
        )
        SELECT domain,host,score FROM totals WHERE position=1 AND NOT ambiguous
        """,
        (metric,),
    )
    return {d: (host, score) for d, host, score in rows}


def draw(
    scores: dict[str, tuple[str, int]], *, metric: str, size: int, seed: str, design: str
) -> list[Target]:
    """Round-robin across ranked bands; each prefix is itself a reproducible sample."""
    if metric not in METRICS | {"visits"} or design not in {"top", "stratified"}:
        raise ValueError("unknown metric or design")
    if not seed.strip() or not 1 <= size <= len(scores):
        raise ValueError(f"choose a seed and 1 to {len(scores)} domains")
    direction = 1 if metric == "tranco" else -1
    ordered = sorted(scores, key=lambda d: (direction * scores[d][1], d))
    if design == "top":
        return [Target(scores[d][0], d, "top", 1.0, scores[d][1]) for d in ordered[:size]]
    bands = {
        "1-1000": ordered[:1000],
        "1001-10000": ordered[1000:10000],
        "10001+": ordered[10000:],
    }
    if size < sum(bool(b) for b in bands.values()):
        raise ValueError("stratified design requires at least one draw per nonempty band")
    for band in bands.values():
        band.sort(key=lambda d: selection_key(seed, d))
    pairs = list(
        islice(
            (
                (key, d)
                for row in zip_longest(*bands.values())
                for key, d in zip(bands, row, strict=True)
                if d is not None
            ),
            size,
        )
    )
    counts = Counter(k for k, _ in pairs)
    return [Target(scores[d][0], d, k, counts[k] / len(bands[k]), scores[d][1]) for k, d in pairs]


def summarize(
    rows: Iterable[tuple[bool | None, float | None, float]],
) -> dict[str, float | int | None]:
    """(Observation, exposure, inclusion probability). Do not impute missing outcomes."""
    total = known = positive = 0.0
    n = missing = zero = observed = 0
    for value, exposure, probability in rows:
        if value is not None and type(value) is not bool:
            raise ValueError("expected a boolean outcome or null")
        n += 1
        if not 0 < probability <= 1:
            raise ValueError("invalid selection probability")
        if exposure is None:
            missing += 1
            continue
        if not isfinite(exposure) or exposure < 0:
            raise ValueError("invalid weight")
        if exposure == 0:
            zero += 1
            continue
        weight = exposure / probability
        total += weight
        if not isfinite(total):
            raise ValueError("non-finite total weight")
        if value is not None:
            observed += 1
            known += weight
            if value:
                positive += weight
    return {
        "units": n,
        "missing_weight": missing,
        "zero_weight": zero,
        "observed": observed,
        "observed_mass": known / total if total else None,
        "share": positive / known if known else None,
        "if_unknown_no": positive / total if total else None,
        "if_unknown_yes": (positive + (total - known)) / total if total else None,
    }


def exposure(metric: str, score: int | None) -> float | None:
    if metric not in METRICS | {"equal", "visits"}:
        raise ValueError("unknown metric")
    if score is not None and (score < 0 or (metric == "tranco" and not score)):
        raise ValueError("invalid score")
    if metric == "equal":
        return 1
    if score is None:
        return None
    if metric == "tranco":
        return 1 / sqrt(score)
    return score
