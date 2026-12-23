"""One slow system-resolver check for first-wave address failures. No HTTP, no IP log."""

import asyncio
import fcntl
import json
import os
from collections import Counter
from datetime import UTC, datetime

from web_openness.governance import CeaseList
from web_openness.safety import URLSafetyError, validate_public_url

if __package__:
    from . import recover_redirects as prior
else:
    import recover_redirects as prior

OUT = prior.OUT.parent / "wave-1-followup"


async def check():
    rows, _ = prior.inventory()
    hosts = [h for h, row in rows.items() if row.get("rules") == "URLSafetyError"]
    _, held = prior.first_wave.frame()
    if len(hosts) != 175 or set(hosts) & held:
        raise ValueError("unexpected DNS cohort")
    pace = prior.RecoveryPace(OUT, interval=2.75)
    path = OUT / "dns.jsonl"
    results = {}
    if path.exists():
        for line in path.read_text().splitlines():
            row = json.loads(line)
            if row["host"] not in hosts or row["host"] in results:
                raise ValueError("unexpected DNS receipt")
            results[row["host"]] = row["result"]
    with path.open("a") as log:
        for host in hosts:
            if host in results:
                continue
            await pace.wait()
            result = "opt_out"
            if not CeaseList.load(prior.pilot.CEASE).blocks(host):
                try:
                    await validate_public_url(f"https://{host}/", timeout=10)
                    result = "public_address"
                except URLSafetyError as exc:
                    result = exc.code
            results[host] = result
            row = {"host": host, "result": result, "at": datetime.now(UTC).isoformat()}
            print(json.dumps(row), file=log, flush=True)
            if len(results) % 25 == 0:
                print(len(results), dict(Counter(results.values())), flush=True)


if __name__ == "__main__":
    os.umask(0o077)
    OUT.mkdir(mode=0o700, exist_ok=True)
    with (OUT / ".dns.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        asyncio.run(check())
