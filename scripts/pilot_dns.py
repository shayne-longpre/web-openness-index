"""Gap-only public DNS observations. No page requests, raw DNS answers or IP addresses."""

import argparse
import asyncio
import fcntl
import hashlib
import json
import os
from collections import Counter
from datetime import UTC, datetime, timedelta

from web_openness.governance import CeaseList
from web_openness.probes.base import ProbeContext
from web_openness.probes.dns_metadata import DNSMetadataProbe

if __package__:
    from . import pilot_matrix
    from . import pilot_pairs as pairs
    from . import pilot_recovery as recovery
    from .wave_report import write
else:
    import pilot_matrix
    import pilot_pairs as pairs
    import pilot_recovery as recovery
    from wave_report import write

OUT = pairs.sources.OUT / "dns"
PANEL_HASH = "247be5c54a49c35953de93aed8957ac1d7e6c8efc7c1b9400a99c0657cb455c8"
REPAIR_HASH = "20aed8f2ca79d026da2354706d60ef7f2ec72eabe0bc4197c49c0dce01d7631f"
REVIEWED_BEFORE = datetime(2026, 12, 20, 19, 45, tzinfo=UTC)
KEYS = (
    "agent.tollbit_gateway",
    "infrastructure.edge_provider",
    "infrastructure.edge_service_hints",
    "infrastructure.dns_provider",
    "infrastructure.hosting_provider",
)


def plan():
    targets, _ = pairs.plan()
    matrix = pairs.sources.OUT / "matrix.jsonl"
    prior = {
        r["sample"] for r in map(json.loads, matrix.read_text().splitlines()) if r.get("dns_at")
    }
    missing = [host for host in targets if host not in prior]
    if hashlib.sha256("\n".join(sorted(missing)).encode()).hexdigest() != PANEL_HASH:
        raise ValueError("review changes to the DNS cohort before collecting")
    return {host: targets[host] for host in missing}


def allowed(target):
    domain = target["domain"]
    cease = CeaseList.load(pairs.runner.pilot.CEASE)
    # The root entry also covers its underscore-prefixed TXT validation label.
    return pairs.eligible(target, cease) and not any(
        cease.blocks(name) for name in (domain, "tollbit." + domain)
    )


def paused():
    return pairs.follow._paused() or any(
        (directory / "STOP").exists()
        for directory in (OUT, OUT / "repair", OUT / "gaps", pairs.OUT, recovery.OUT)
    )


async def inspect(host, probe):
    ctx = ProbeContext(host, "https://" + host, pairs.CONFIG, pilot_matrix.SavedVisit([]))
    observations = await probe.collect(ctx)
    at = observations[KEYS[0]].evidence[0].observed_at
    # Raw error messages can contain resolver addresses or hostnames.
    cells = {
        key: pilot_matrix.cell("unknown", reason="dns_lookup_failed")
        if observations[key].outcome == "error"
        else pilot_matrix._compact(key, observations[key])
        for key in KEYS
    }
    return dict(host=host, at=at.isoformat(), cells=cells)


def _receipts(directory, roster):
    if directory.is_symlink():
        raise ValueError("unexpected DNS directory link")
    result = {}
    for path in directory.glob("*.json"):
        host = path.stem
        if path.is_symlink() or not path.is_file() or host not in roster:
            raise ValueError("unexpected DNS receipt")
        if not path.stat().st_size:
            continue  # An interrupted lookup must not trigger another one.
        row = json.loads(path.read_bytes())
        if (
            row["host"] != host
            or set(row["cells"]) != set(KEYS)
            or not datetime.fromisoformat(row["at"]).tzinfo
            or any(
                c.get("status") not in {"observed", "no_evidence", "unknown", "partial"}
                for c in row["cells"].values()
            )
        ):
            raise ValueError("invalid DNS receipt")
        result[host] = row
    return result


def _reviewed(originals):
    """Freeze the four wholly failed December 20 lookups, never future failures."""
    prior = {
        h: row["at"]
        for h, row in originals.items()
        if datetime.fromisoformat(row["at"]) < REVIEWED_BEFORE
        and all(
            c == {"status": "unknown", "reason": "dns_lookup_failed"} for c in row["cells"].values()
        )
    }
    if hashlib.sha256("\n".join(sorted(prior)).encode()).hexdigest() != REPAIR_HASH:
        raise ValueError("review changes to the DNS repair cohort")
    return prior


def _replacements(directory, prior):
    for host, row in _receipts(directory, prior).items():
        elapsed = datetime.fromisoformat(row["at"]) - datetime.fromisoformat(prior[host])
        if row.get("replaces_at") != prior[host] or elapsed < timedelta(days=1):
            raise ValueError("invalid DNS repair receipt")
        yield host, row


def _originals():
    if not OUT.exists():
        return {}
    rows = _receipts(OUT, plan())
    directory = OUT / "repair"
    if directory.exists() or directory.is_symlink():
        rows.update(_replacements(directory, _reviewed(rows)))
    return rows


def _gaps(rows):
    """Only failed gateway lookups, including the first wave outside the DNS pass."""
    prior = {}
    with (pairs.sources.OUT / "matrix.jsonl").open() as stream:
        for item in map(json.loads, stream):
            host = item["sample"]
            receipt = rows.get(host, item)
            at = receipt.get("dns_at") if host not in rows else receipt["at"]
            if at and receipt["cells"][KEYS[0]]["status"] == "unknown":
                prior[host] = at
    return prior


def load():
    rows = _originals()
    directory = OUT / "gaps"
    if directory.exists() or directory.is_symlink():
        prior = _gaps(rows)
        for host, row in _replacements(directory, prior):
            if row["cells"][KEYS[0]]["status"] in {"observed", "no_evidence"}:
                rows[host] = row
    return rows


async def run(collect=False, *, repair=False, gaps=False):
    targets = plan()
    print(f"DNS cohort: {len(targets)}. HTTP requests: 0.", flush=True)
    if not collect and not repair and not gaps:
        return
    if OUT.is_symlink():
        raise ValueError("unexpected DNS directory link")
    OUT.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (OUT / ".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        directory = OUT
        if gaps:
            prior = _gaps(_originals())
            if len(prior) > 3:
                raise ValueError("review the DNS gap list before a larger pass")
            ready = datetime.now(UTC) - timedelta(days=1)
            roster, _ = pairs.plan()
            targets = {
                h: roster[h] for h, at in prior.items() if datetime.fromisoformat(at) <= ready
            }
            print(f"{len(targets)} old enough; {len(prior) - len(targets)} cooling.")
            directory = OUT / "gaps"
        elif repair:
            prior = _reviewed(_receipts(OUT, targets))
            if any(
                datetime.now(UTC) - datetime.fromisoformat(at) < timedelta(days=1)
                for at in prior.values()
            ):
                raise ValueError("wait 24 hours before a DNS repair")
            targets = {h: t for h, t in targets.items() if h in prior}
            directory = OUT / "repair"
        if repair or gaps:
            if directory.is_symlink():
                raise ValueError("unexpected DNS directory link")
            directory.mkdir(mode=0o700, exist_ok=True)
            print("Reviewed DNS repairs:", len(targets), flush=True)
        probe = DNSMetadataProbe()
        failures = 0
        completed = len(list(directory.glob("*.json")))
        for target in targets.values():
            host = target["host"]
            path = directory / (host + ".json")
            if path.exists() or path.is_symlink() or not allowed(target):
                continue
            if paused():
                break
            await asyncio.sleep(3)
            if paused() or not allowed(target):
                break
            path.touch(mode=0o600, exist_ok=False)
            row = await inspect(host, probe)
            if repair or gaps:
                row["replaces_at"] = prior[host]
            write(path, json.dumps(row, sort_keys=True) + "\n")
            completed += 1
            if completed % 50 == 0:
                print("DNS checkpoint:", completed, flush=True)
            failed = all(cell["status"] == "unknown" for cell in row["cells"].values())
            failures = failures + 1 if failed else 0
            if failures >= 3:
                raise SystemExit("Three consecutive DNS failures; inspect before continuing.")
    rows = load()
    for key in KEYS:
        print(key, dict(Counter(row["cells"][key]["status"] for row in rows.values())))


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    mode = cli.add_mutually_exclusive_group()
    mode.add_argument("--collect", action="store_true")
    mode.add_argument("--gaps", action="store_true", help="failed gateway lookups after 24 hours")
    mode.add_argument(
        "--repair", action="store_true", help="recheck only four reviewed failures once"
    )
    os.umask(0o077)
    args = cli.parse_args()
    asyncio.run(run(**vars(args)))
