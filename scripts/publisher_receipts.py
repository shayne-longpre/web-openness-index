"""Publish only the URL, status and digest of the selected page, never its body or headers."""

import argparse
import json
from pathlib import Path


def summarize(manifests: list[Path]) -> list[dict]:
    receipts = []
    for path in manifests:
        capture = json.loads(path.read_text())
        limits = capture["limits"]
        if not any(limits.get(key) for key in ("page_only", "policy_page", "selected_page")):
            raise ValueError(f"not a selected-page capture: {path}")
        for case in capture["cases"]:
            inputs = json.loads(Path(case["inputs"]).read_text())
            page = next((r for r in inputs if r["requested_url"] == case["target"]), {})
            receipts.append(
                {
                    "case": case["id"],
                    "url": case["target"],
                    "started": capture["started_at"],
                    "requests": case["request_count"],
                    "status": page.get("status"),
                    "complete": page.get("status") == 200
                    and page.get("truncated") is False
                    and not page.get("error"),
                    "sha256": page.get("sha256"),
                    "run": Path(case["snapshot"]).stem,
                }
            )
    if len({r["case"] for r in receipts}) != len(receipts):
        raise ValueError("overlapping capture cases")
    return receipts


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifests", nargs="+", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    with args.output.open("x") as dest:
        dest.write(json.dumps(summarize(args.manifests), indent=2) + "\n")
