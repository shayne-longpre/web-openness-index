"""Read the frozen panel and pick a single, verifiable visit per host. No network."""

import gzip
import json
from datetime import datetime
from types import SimpleNamespace
from urllib.parse import urlsplit

from web_openness.probes.provider_signals import challenge_actions
from web_openness.redirects import recovery_url

if __package__:
    from . import crux_pilot
    from .replay_static_pilot import SavedVisit, disposition
else:
    import crux_pilot
    from replay_static_pilot import SavedVisit, disposition

OUT = crux_pilot.OUT.parent / "crux-indicators"
PRIOR = (
    "wave-1",
    "wave-1-redirects",
    "wave-1-followup",
    "wave-1-review",
    "static-pilot-2026-12-17",
)


def _read(path):
    if path.is_symlink() or not path.is_file():
        raise ValueError("invalid receipt path")
    with gzip.open(path) as stream:
        return json.load(stream)


def _visit(visit, source, *, root_only=False):
    host, rows = visit["host"], visit["requests"]
    if rows and rows[0]["url"] != f"https://{host}/robots.txt":
        raise ValueError("missing same-origin rules")
    if root_only:  # The earlier static pilot can have a third request for a story.
        rows = rows[:2]
    for row in rows[1:]:
        url = urlsplit(row["url"])
        if url.scheme != "https" or url.netloc != host or url.path == "/robots.txt":
            raise ValueError("inconsistent page origin")
    # Only the final response supplies page content. Preserve intermediate headers
    # privately so a delivery marker seen before a redirect isn't silently lost.
    redirects = rows[1:-1]
    if redirects:
        rows = [rows[0], rows[-1]]
    return {**visit, "source": source, "requests": rows, "redirects": redirects}


def primary(target):
    """The most recent origin in one Chrome visit, never another host's rules."""
    if target["review_status"] != "eligible":
        return None
    host = target["host"]
    path = crux_pilot.OUT / (host + ".json.gz")
    if path.is_symlink():
        raise ValueError("unexpected sample receipt link")
    if not path.exists() or not path.stat().st_size:
        return None
    raw = _read(path)
    result = raw["result"]
    if result["host"] != host or result["entry"] != target["url"] or result["stage"] != "crux":
        raise ValueError("unexpected Chrome visit")
    if not raw["visits"]:
        return None
    visit = raw["visits"][-1]
    if visit["host"] not in {target["domain"], "www." + target["domain"]}:
        raise ValueError("unreviewed landing host")
    return _visit({**visit, "end": result["end"]}, "crux-wave-1")


def prior_visits(targets):
    """Reuse only exact-host evidence from the earlier rounds; never mix dates or paths."""
    wanted = {t["host"] for t in targets if t["review_status"] == "prior_sample"}
    best = {}
    for source in PRIOR:
        for path in (OUT.parent / source).glob("*.json.gz"):
            if not path.stat().st_size:
                continue
            raw = _read(path)
            for v in raw.get("visits", [raw]):
                host = v["host"]
                if host not in wanted or not v["requests"]:
                    continue
                visit = _visit(v, source, root_only=source.startswith("static-pilot"))
                rows = visit["requests"]
                if len(rows) > 1 and rows[-1]["url"] != f"https://{host}/":
                    continue
                if host not in best or datetime.fromisoformat(
                    rows[0]["at"]
                ) > datetime.fromisoformat(best[host]["requests"][0]["at"]):
                    best[host] = visit
    return best


def verified_aliases(targets):
    """Recover a saved apex/www landing only from the exact visit that redirected there."""
    aliases = {}
    for host, primary_visit in prior_visits(targets).items():
        rows = primary_visit["requests"]
        root = f"https://{host}/"
        hop = rows[-1]
        destination = hop.get("safe_redirect")
        if not destination or not (
            len(rows) == 2
            and hop["url"] == root
            and hop["status"] in {301, 302, 303, 307, 308}
            and hop["error"] == "TooManyRedirects"
            and not hop["truncated"]
            and recovery_url(root, destination) == destination
            and urlsplit(destination).hostname != host
            and challenge_actions(
                SimpleNamespace(headers=hop["headers"], status_code=hop["status"])
            )
            == []
        ):
            continue
        source = primary_visit["source"]
        path = OUT.parent / source / (host + ".json.gz")
        if not path.is_file():
            continue
        raw = _read(path)
        if len(raw.get("visits", [])) != 2:
            continue
        first, second = raw["visits"]
        if first["host"] != host or first["requests"] != rows:
            continue
        landing = _visit(second, source)
        if len(second["requests"]) != 2:
            continue
        times = [datetime.fromisoformat(r["at"]) for r in rows + second["requests"]]
        if (
            raw["result"]["host"] != host
            or landing["host"] != urlsplit(destination).hostname
            or second["requests"][1]["url"] != destination
            or any(not t.tzinfo for t in times)
            or times != sorted(times)
            or raw["result"]["status"] != [r["status"] for r in rows + second["requests"]]
        ):
            raise ValueError("unverified prior alias")
        aliases[host] = {**landing, "redirected_from": root}
    return aliases


async def saved_page(row):
    result = await SavedVisit([row]).get(row["url"])
    return result if disposition(result) == "html" else None
