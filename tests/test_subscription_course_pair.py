"""Offline course declarations. For full replay, pipe either pinned source
unchanged to `python tests/test_subscription_course_pair.py`. No files are saved.
"""

import asyncio
import hashlib
import importlib
import json
import sys
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[1]
CASES = json.loads((ROOT / "validation/subscription-course-pair.json").read_text())["cases"]


async def check(case: dict[str, Any], body: bytes, digest: str) -> None:
    measure = importlib.import_module("replay_archived_work").measure
    result = await measure(
        body, url=case["work"]["contentUrl"], sha256=digest, expected=case["expected"]
    )
    assert result["outcome"] == case["outcome"] == "observed"
    assert result["value"] is case["value"] is case["expected"]
    assert result["matched"] and result["publisher_requests"] == 0


@pytest.mark.parametrize("case", CASES, ids=lambda case: case["case"])
async def test_course_declaration(case: dict[str, Any], monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.syspath_prepend(str(ROOT / "scripts"))
    work = case["work"]
    # The independent free-access field must not supply the subscription label.
    for node in (work, {k: v for k, v in work.items() if k != "isAccessibleForFree"}):
        body = f'<script type="application/ld+json">{json.dumps(node)}</script>'.encode()
        await check(case, body, hashlib.sha256(body).hexdigest())


if __name__ == "__main__":
    sys.path.insert(0, str(ROOT / "scripts"))
    raw = sys.stdin.buffer.read(500_001)
    digest = hashlib.sha256(raw).hexdigest()
    (case,) = [item for item in CASES if item["source_sha256"] == digest]
    if case["format"] == "notebook":
        output = json.loads(raw)["cells"][3]["outputs"][0]["data"]
        raw = "".join(output["text/plain"]).encode()
    html = raw[: raw.index(b"</html>") + len(b"</html>")]
    assert len(html) == case["html_bytes"]
    asyncio.run(check(case, html, case["html_sha256"]))
    print(case["case"], "matched requiresSubscription =", case["expected"])
