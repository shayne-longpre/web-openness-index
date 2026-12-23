"""Offline only: keep the sampled host, its presumed role and observed results distinct."""

import hashlib
import json
import lzma
from collections import defaultdict

from web_openness.domains import registrable_domain
from web_openness.redirects import recovery_url

CRUX_BANDS = (1000, 5000, 10000, 50000, 100000, 500000, 1000000)


def evidence(rows):
    rules = any(r.get("rules") in {"parsed", "missing"} for r in rows)
    html = any((r.get("home") or {}).get("result") == "html" for r in rows)
    return rules, html


def responded(rows):
    return any(any(row.get("status", [])) for row in rows)


def breakdown(targets, observations):
    """Count each sampled name once. HTML is evidence of a response, not of a site type."""
    groups = {}
    seen = set()
    for target in targets:
        host = target["host"]
        if host in seen:
            raise ValueError("duplicate sample host")
        seen.add(host)
        kind = target.get("review", {}).get("candidate_kind", "unknown")
        group = groups.setdefault(kind, {"total": 0, "responded": 0, "rules": 0, "html": 0})
        rows = observations.get(host, ())
        if any(
            r["host"] != host and registrable_domain(r["host"]) != registrable_domain(host)
            for r in rows
        ):
            raise ValueError("observation outside sampled site")
        rules, html = evidence(rows)
        group["total"] += 1
        group["responded"] += responded(rows)
        group["rules"] += rules
        group["html"] += html
    if observations.keys() - seen:
        raise ValueError("unplanned sample host")
    return groups


def _sources(wikidata, universities):
    for path in wikidata:
        for batch in map(json.loads, path.read_text().splitlines()):
            for row in batch["statements"]:
                if row["host"] in batch["hosts"]:
                    yield row["host"], row["url"], "wikidata:" + row["item"]
    if universities is not None:
        for row in json.loads(universities.read_bytes()):
            for domain in row["domains"]:
                for url in row["web_pages"]:
                    yield domain, url, "university-directory"


def crux_roots(hosts, directory, *, checksum, bands=CRUX_BANDS):
    """Join a pinned Chrome UX origin export locally; never dereference an input URL."""
    wanted = {f"https://{p}{h}": h for h in hosts for p in ("", "www.")}
    matches = defaultdict(dict)
    digest = hashlib.sha256()
    files = {rank: directory / f"{rank}.txt.xz" for rank in bands}
    for path in files.values():
        digest.update(path.read_bytes())
    if digest.hexdigest() != checksum:
        raise ValueError("changed CrUX origin export")
    for rank, path in files.items():
        with lzma.open(path, "rt", encoding="utf-8") as stream:
            for line in stream:
                origin = line.rstrip("\n")
                if host := wanted.get(origin):
                    matches[host][origin + "/"] = rank
    return dict(matches)


def candidate_roots(targets, observations, *, wikidata=(), universities=None, crux=None):
    """Suggest untried www origins only; a directory listing never confers permission."""
    evidence = defaultdict(lambda: defaultdict(set))
    for host, url, source in _sources(wikidata, universities):
        if host in observations and url in {
            f"https://{prefix}{host}{suffix}" for prefix in ("", "www.") for suffix in ("", "/")
        }:
            evidence[host][url.removesuffix("/") + "/"].add(source)
    for host, urls in (crux or {}).items():
        for url in urls:
            evidence[host][url].add("crux")

    candidates = {}
    for target in targets:
        host = target["host"]
        review = target.get("review", {})
        if review.get("candidate_kind") != "site" or review.get("label_status") == "legacy":
            continue
        urls = evidence.get(host)
        if not urls or len(urls) != 1:  # No HTTPS root, or competing roots.
            continue
        url, sources = next(iter(urls.items()))
        if url != f"https://www.{host}/" or recovery_url(f"https://{host}/", url) != url:
            continue  # Not a distinct, same-registrant www.
        rows = observations[host]
        if rows and all(
            r["host"] == host
            and r["end"] == "rules_unknown"
            and r.get("rules")
            in {"redirect", "ConnectTimeout", "ConnectError", "ReadTimeout", "URLSafetyError"}
            and not r.get("home")
            and r.get("status") in ([None], [301], [302], [303], [307], [308])
            for r in rows
        ):
            candidates[host] = {"url": url, "sources": sorted(sources)}
    return candidates


if __name__ == "__main__":
    # Keep the supplementary matches independent of the frozen top-million join.
    if __package__:
        from . import first_wave, study
    else:
        import first_wave
        import study

    hosts, _ = first_wave.frame()
    catalogs = first_wave.PLAN.parent
    extra = crux_roots(
        hosts,
        catalogs / "crux-202611",
        bands=(5000000, 10000000, 50000000),
        checksum="8bf44b80918d8bf0fe1064879c1b976e77b66051d322069cab2361d23db5903a",
    )
    study.write_json(catalogs / "wave-1-extra-origins.json", extra)
