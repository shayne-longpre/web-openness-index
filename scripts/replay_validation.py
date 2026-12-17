"""Replay complete saved robots/page responses through the scanner, with no network.

Body replay requires decoded text to match the recorded body hash. Response-only
replay instead preserves header strings/cookie names and omits page bodies; this
also supports bounded/truncated pages, whose headers were received completely.
Redirects and transport failures belong in local-server tests.
"""

import argparse
import asyncio
import hashlib
import json
from pathlib import Path
from typing import Any

import httpx

from web_openness.config import ScanConfig
from web_openness.models import Confidence, ObservationOutcome
from web_openness.pipeline import Scanner, normalize_target
from web_openness.probes import (
    HomepageProbe,
    MetadataProbe,
    PageSignalsProbe,
    PolicySignalsProbe,
    ResponseProbe,
    RobotsProbe,
    SitemapProbe,
)
from web_openness.probes.base import Probe, observation
from web_openness.storage import write_snapshot
from web_openness.validation import collector_fingerprint


async def replay(
    captures: list[Path],
    labels: Path,
    output: Path,
    *,
    discovery_only: bool = False,
    response_only: bool = False,
    policy_page_only: bool = False,
) -> None:
    expected = json.loads(labels.read_text())["labels"]
    if sum((response_only, discovery_only, policy_page_only)) > 1:
        raise ValueError("choose one replay scope")
    if policy_page_only and any(
        row["signal"] not in {"legal.ai_restrictions", "legal.scraping_restrictions"}
        for row in expected
    ):
        raise ValueError("selected policy page replay requires policy labels")
    selected = {row["case"] for row in expected}
    sources = [
        case
        for path in captures
        for case in json.loads(path.read_text())["cases"]
        if case["id"] in selected
    ]
    if len(sources) != len(selected) or {case["id"] for case in sources} != selected:
        raise ValueError("each labeled case must occur in exactly one supplied capture")
    output.mkdir(parents=True, exist_ok=False)
    manifest: dict[str, Any] = {
        "mode": (
            "offline_response_replay"
            if response_only
            else "offline_selected_policy_page"
            if policy_page_only
            else "offline_discovery_replay"
            if discovery_only
            else "offline_http_replay"
        ),
        "live_requests": 0,
        "code_sha256": collector_fingerprint(),
        "source_captures": [str(p) for p in captures],
        "cases": [],
        "limitations": (
            "Page bodies omitted; original header strings and cookie names replayed. "
            "Only robots bodies are hash-verified. HTTP version is not reconstructed "
            "when the original capture omitted it."
        )
        if response_only
        else "Only the selected policy document was assessed; links were not followed."
        if policy_page_only
        else None,
    }
    for case in sources:
        _, origin = normalize_target(case["target"])
        rows = json.loads(Path(case["inputs"]).read_text())
        urls = {f"{origin}/robots.txt"}
        probes: list[Probe] = [RobotsProbe()]
        if discovery_only:
            if any(
                row["case"] == case["id"] and row["signal"].startswith("metadata.sitemap_")
                for row in expected
            ):
                # Use the recorded request target, not a filename guess such as /sitemap.xml.
                saved = json.loads(Path(case["snapshot"]).read_text())
                evidence = saved["observations"]["metadata.sitemap_status"]["evidence"]
                urls.update(item["source_url"] for item in evidence)
                probes.append(SitemapProbe())
        elif response_only:
            # A robots stop may mean the page was never requested.
            urls.update(
                row["requested_url"] for row in rows if row["requested_url"] == case["target"]
            )
            probes.extend((HomepageProbe(), ResponseProbe()))
        elif policy_page_only:
            # Measure only the permitted document; never turn partial site discovery
            # into a site-wide negative. The regular scan keeps its own result.
            urls.update(
                row["requested_url"] for row in rows if row["requested_url"] == case["target"]
            )
            probes.extend((HomepageProbe(), PolicySignalsProbe(follow_links=False)))
        else:
            urls.add(case["target"])
            probes.extend(
                (HomepageProbe(), MetadataProbe(), PageSignalsProbe(), PolicySignalsProbe())
            )
        responses = {}
        for row in rows:
            if row["requested_url"] not in urls:
                continue
            headers_only = response_only and row["requested_url"] != f"{origin}/robots.txt"
            body = b"" if headers_only else row["text"].encode("utf-8")
            digest = hashlib.sha256(body).hexdigest() if body else None
            if (
                row["error"]
                or (row["truncated"] and not headers_only)
                or row["status"] is None
                or row["final_url"] != row["requested_url"]
                or (digest != row["sha256"] and not headers_only)
            ):
                raise ValueError(f"case cannot be faithfully replayed: {case['id']}")
            responses[row["requested_url"]] = (row, body)
        if set(responses) != urls:
            raise ValueError(f"case is missing a required response: {case['id']}")
        if any(
            label["case"] == case["id"] and label["signal"] == "crawler.page_directives"
            for label in expected
        ) and (
            case["target"] not in responses or "robots_tags" not in responses[case["target"]][0]
        ):
            raise ValueError("original page capture did not record X-Robots-Tag headers")

        def respond(
            request: httpx.Request, responses: dict[str, Any] = responses
        ) -> httpx.Response:
            # No fallback fetch; an unexpected request fails this replay.
            row, body = responses[str(request.url)]
            headers = {
                k: v
                for k, v in row["headers"].items()
                if k not in {"content-encoding", "content-length"}
            }
            response = httpx.Response(
                row["status"],
                headers=[
                    *headers.items(),
                    *(("x-robots-tag", v) for v in row.get("robots_tags", [])),
                ],
                content=body,
            )
            if response_only:
                # HTTPX has already cached decoded content; restore declarations without
                # asking it to decompress this reconstructed body a second time.
                for name in ("content-encoding", "content-length"):
                    if name in row["headers"]:
                        response.headers[name] = row["headers"][name]
                for name in row.get("cookie_names", []):
                    response.headers = httpx.Headers(
                        [*response.headers.multi_items(), ("set-cookie", f"{name}=discarded")]
                    )
                if row.get("http_version"):
                    response.extensions["http_version"] = row["http_version"].encode()
            return response

        snapshot = await Scanner(
            ScanConfig(
                page_mode=True,
                request_budget=len(urls),
                request_delay_seconds=0,
                politeness_db_path=None,
                max_politeness_wait_seconds=10,
                transient_retry_limit=0,
            ),
            probes=probes,
            transport=httpx.MockTransport(respond),
        ).scan(case["target"])
        if response_only and case["target"] in responses:
            row, _ = responses[case["target"]]
            if not row.get("http_version"):
                snapshot.observations["network.http_version"] = observation(
                    None,
                    confidence=Confidence.UNKNOWN,
                    score=0.0,
                    method="source capture omitted HTTP version; replay cannot reconstruct it",
                    outcome=ObservationOutcome.ERROR,
                )
        manifest["cases"].append(
            {
                "id": case["id"],
                "target": case["target"],
                "source_snapshot": case["snapshot"],
                "snapshot": str(write_snapshot(snapshot, output / "snapshots")),
            }
        )
    (output / "capture.json").write_text(json.dumps(manifest, indent=2) + "\n")
    print(f"Replayed {len(sources)} cases; zero live requests: {output / 'capture.json'}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("captures", nargs="+", type=Path)
    parser.add_argument("--labels", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument(
        "--policy-page-only",
        action="store_true",
        help="compare the selected document alone, not any linked terms",
    )
    modes.add_argument(
        "--discovery-only",
        action="store_true",
        help="replay robots and captured sitemap responses only",
    )
    modes.add_argument(
        "--response-only",
        action="store_true",
        help="replay response headers/cookie names; page bodies are not reconstructed",
    )
    args = parser.parse_args()
    if not args.output.resolve().is_relative_to(Path("data/validation").resolve()):
        parser.error("private replay output must stay under ignored data/validation/")
    asyncio.run(
        replay(
            args.captures,
            args.labels,
            args.output,
            discovery_only=args.discovery_only,
            response_only=args.response_only,
            policy_page_only=args.policy_page_only,
        )
    )


if __name__ == "__main__":
    main()
