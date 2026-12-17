"""Reparse captured page metadata without contacting websites; preserve original runs."""

import argparse
import asyncio
import json
from pathlib import Path
from uuid import uuid4

from web_openness import __version__
from web_openness.client import FetchResult, SiteClient
from web_openness.config import ScanConfig
from web_openness.probes.base import ProbeContext, evidence_from_fetch
from web_openness.probes.metadata import MetadataProbe
from web_openness.schema import load_domain_snapshot_json
from web_openness.storage import write_snapshot
from web_openness.validation import collector_fingerprint


async def recheck(capture_path: Path, output: Path) -> None:
    manifest = json.loads(capture_path.read_text())
    output.mkdir(parents=True, exist_ok=False)
    manifest.update(
        mode="offline_metadata_recheck",
        source_capture=str(capture_path),
        source_code_sha256=manifest["code_sha256"],
        code_sha256=collector_fingerprint(),
        live_requests=0,
    )
    for case in manifest["cases"]:
        if not case.get("snapshot"):
            continue
        snapshot = load_domain_snapshot_json(Path(case["snapshot"]).read_text())
        responses = json.loads(Path(case["inputs"]).read_text())
        source = next(
            (
                row
                for row in responses
                if row["requested_url"] == snapshot.target_url
                and row["status"] == 200
                and not row["error"]
                and "html" in row["headers"].get("content-type", "")
            ),
            None,
        )
        if source is None:
            continue
        record = next(
            row for row in snapshot.requests if row.requested_url == source["requested_url"]
        )
        fetched = FetchResult(
            requested_url=source["requested_url"],
            final_url=source["final_url"],
            status_code=source["status"],
            http_version=None,
            headers=source["headers"],
            robots_tags=tuple(source.get("robots_tags", [])),
            body=source["text"].encode(),
            truncated=source["truncated"],
            error=None,
            evidence=record,
        )
        config = ScanConfig()
        context = ProbeContext(
            domain=snapshot.domain,
            origin=snapshot.origin,
            config=config,
            client=SiteClient(config),
            target_url=snapshot.target_url,
            shared={
                "homepage_html": source["text"],
                "homepage_response": fetched,
                "homepage_evidence": evidence_from_fetch(fetched),
                "robots_allows_followup": True,
            },
        )
        checks = await MetadataProbe().collect(context)
        if "robots_tags" not in source:
            checks.pop("crawler.page_directives", None)
        snapshot.observations.update(checks)
        case["source_snapshot_run_id"] = snapshot.run_id
        snapshot.run_id = str(uuid4())
        snapshot.collector_version = f"{__version__}-offline-metadata-recheck"
        case["snapshot"] = str(write_snapshot(snapshot, output / "snapshots"))
    (output / "capture.json").write_text(json.dumps(manifest, indent=2) + "\n")
    print(f"Rechecked metadata offline: {output / 'capture.json'}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("capture", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if not args.output.resolve().is_relative_to(Path("data/validation").resolve()):
        parser.error("private recheck output must stay under ignored data/validation/")
    asyncio.run(recheck(args.capture, args.output))


if __name__ == "__main__":
    main()
