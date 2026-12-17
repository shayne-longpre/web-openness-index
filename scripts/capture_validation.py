"""Small live capture for independent labeling; never run by CI.

The real scanner runs unchanged. A wrapper retains its bounded response inputs
privately so labels can be made without consulting predictions or fetching again.
No archive requests, authentication, or challenge handling. Browser is opt-in,
with four first-party requests by default and no interactions.
"""

import argparse
import asyncio
import json
from collections.abc import Mapping
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import patch

from web_openness.browser_policy import BrowserPolicy
from web_openness.client import FetchResult, SiteClient
from web_openness.config import ScanConfig
from web_openness.pipeline import Scanner
from web_openness.probes import (
    BrowserProbe,
    HomepageProbe,
    MetadataProbe,
    OpenAPIProbe,
    PageSignalsProbe,
    PolicySignalsProbe,
    ResponseProbe,
    RobotsProbe,
)
from web_openness.storage import write_snapshot
from web_openness.validation import collector_fingerprint


async def capture(
    targets: list[dict[str, str]],
    output: Path,
    *,
    page_only: bool = False,
    policy_page: bool = False,
    selected_page: bool = False,
    robots_only: bool = False,
    openapi_only: bool = False,
    browser_pair: bool = False,
    no_redirects: bool = False,
    browser_max_requests: int = 4,
) -> None:
    if not 1 <= len(targets) <= 8:
        raise ValueError("this laptop capture accepts one to eight explicit targets")
    if sum((robots_only, browser_pair, policy_page, selected_page, page_only, openapi_only)) > 1:
        raise ValueError("choose one capture profile")
    if not 4 <= browser_max_requests <= 10 or (
        browser_max_requests != 4 and (not browser_pair or len(targets) != 1)
    ):
        raise ValueError("a 5-10 request allowance requires exactly one explicit browser pair")
    output.mkdir(parents=True, exist_ok=False)
    lightweight_pair = robots_only or browser_pair or policy_page or selected_page
    budget = 2 if lightweight_pair else 3 if page_only or openapi_only else 6
    if no_redirects and (robots_only or page_only):
        budget = 1 if robots_only else 2
    config = ScanConfig(
        page_mode=True,
        request_budget=budget,
        browser_policy=BrowserPolicy(
            enabled=browser_pair,
            max_requests=browser_max_requests,
            max_third_party_requests=0,
            max_response_bytes=250_000,
            max_total_response_bytes=500_000,
        ),
        request_delay_seconds=5,
        max_politeness_wait_seconds=10,
        timeout_seconds=10,
        domain_timeout_seconds=80,
        max_response_bytes=500_000,
        transient_retry_limit=0,
        cease_list_path=Path("examples/cease_list.txt"),
    )
    if policy_page or selected_page or no_redirects:
        config = replace(config, max_redirects=0)
    summary = {
        "code_sha256": collector_fingerprint(),
        "started_at": datetime.now(UTC).isoformat(),
        "limits": {
            "concurrency": 1,
            "requests_per_target": config.request_budget,
            "delay_seconds": 5,
            "max_redirects": config.max_redirects,
            "response_bytes": 500_000,
            "retries": 0,
            "browser": browser_pair,
            "browser_max_requests": browser_max_requests if browser_pair else 0,
            "browser_max_response_bytes": config.browser_policy.max_response_bytes
            if browser_pair
            else 0,
            "browser_max_total_bytes": config.browser_policy.max_total_response_bytes
            if browser_pair
            else 0,
            "browser_wall_seconds": config.browser_policy.wall_time_seconds if browser_pair else 0,
            "archive": False,
            "page_only": page_only,
            "policy_page": policy_page,
            "selected_page": selected_page,
            "robots_only": robots_only,
            "openapi_only": openapi_only,
        },
        "cases": [],
    }
    original = SiteClient.get
    for target in targets:
        responses: list[dict[str, object]] = []

        async def record(
            client: SiteClient,
            url: str,
            *,
            conditional_headers: Mapping[str, str] | None = None,
            _responses: list[dict[str, object]] = responses,
        ) -> FetchResult:
            result = await original(client, url, conditional_headers=conditional_headers)
            _responses.append(
                {
                    "requested_url": result.requested_url,
                    "final_url": result.final_url,
                    "status": result.status_code,
                    "http_version": result.http_version,
                    "headers": result.headers,
                    "cookie_names": result.cookie_names,
                    "robots_tags": result.robots_tags,
                    "text": result.text,
                    "truncated": result.truncated,
                    "error": result.error,
                    "sha256": result.evidence.content_sha256,
                    "observed_at": result.evidence.started_at.isoformat(),
                }
            )
            return result

        case: dict[str, object] = {"id": target["id"], "target": target["url"]}
        print(
            f"Capturing {target['id']} (at most {config.request_budget} HTTP attempts)", flush=True
        )
        try:
            with patch.object(SiteClient, "get", record):
                if robots_only:
                    scanner = Scanner(config, probes=(RobotsProbe(),))
                elif selected_page:
                    scanner = Scanner(
                        config,
                        probes=(
                            RobotsProbe(),
                            HomepageProbe(),
                            PageSignalsProbe(),
                            PolicySignalsProbe(),
                        ),
                    )
                elif policy_page:
                    scanner = Scanner(
                        config, probes=(RobotsProbe(), HomepageProbe(), PolicySignalsProbe())
                    )
                elif browser_pair:
                    scanner = Scanner(
                        config, probes=(RobotsProbe(), HomepageProbe(), BrowserProbe())
                    )
                elif openapi_only:
                    scanner = Scanner(
                        config,
                        probes=(RobotsProbe(), HomepageProbe(), MetadataProbe(), OpenAPIProbe()),
                    )
                elif page_only:
                    scanner = Scanner(
                        config,
                        probes=(
                            RobotsProbe(),
                            HomepageProbe(),
                            ResponseProbe(),
                            MetadataProbe(),
                            PageSignalsProbe(),
                        ),
                    )
                else:
                    scanner = Scanner(config)
                snapshot = await scanner.scan(target["url"])
            case["snapshot"] = str(write_snapshot(snapshot, output / "snapshots"))
            case["request_count"] = snapshot.request_count
            case["scan_notes"] = len(snapshot.errors)
        except Exception as exc:
            case["failure"] = f"{type(exc).__name__}: {exc}"
        finally:
            # Raw evidence is private; public reports contain labels and short facts only.
            evidence_path = output / f"{target['id']}-inputs.json"
            evidence_path.write_text(json.dumps(responses, indent=2) + "\n", encoding="utf-8")
            case["inputs"] = str(evidence_path)
            summary["cases"].append(case)
            (output / "capture.json").write_text(json.dumps(summary, indent=2) + "\n")
        print(
            f"Finished {target['id']}: {case.get('request_count', 'unknown')} attempts", flush=True
        )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--targets", type=Path, default=Path("validation/targets.json"))
    parser.add_argument(
        "--output", type=Path, required=True, help="new private directory under data/validation/"
    )
    parser.add_argument("--case", action="append", help="only these case IDs")
    parser.add_argument("--no-redirects", action="store_true", help="stop at the first redirect")
    parser.add_argument(
        "--browser-max-requests",
        type=int,
        choices=range(4, 11),
        default=4,
        help="first-party browser requests (default 4; a larger budget requires a single case)",
    )
    profiles = parser.add_mutually_exclusive_group()
    profiles.add_argument(
        "--selected-page",
        action="store_true",
        help="read page metadata and policy on the selected URL only; no redirects or retries",
    )
    profiles.add_argument(
        "--browser-pair",
        action="store_true",
        help="direct page and one fresh render; no third parties",
    )
    profiles.add_argument(
        "--openapi-only",
        action="store_true",
        help="robots, page, and at most one advertised description",
    )
    profiles.add_argument(
        "--policy-page",
        action="store_true",
        help="robots + selected policy URL only, using the production policy probe",
    )
    profiles.add_argument(
        "--page-only", action="store_true", help="robots + page only; no DNS/TLS probes"
    )
    profiles.add_argument(
        "--robots-only", action="store_true", help="only crawler declarations; no page fetch"
    )
    args = parser.parse_args()
    if not args.output.resolve().is_relative_to(Path("data/validation").resolve()):
        parser.error("capture output must stay under the ignored data/validation/ directory")
    targets = json.loads(args.targets.read_text())
    if args.case:
        unknown = set(args.case) - {target["id"] for target in targets}
        if unknown:
            parser.error(f"unknown case IDs: {', '.join(sorted(unknown))}")
        targets = [target for target in targets if target["id"] in args.case]
    for target in targets:
        case_id = target["id"]
        if not case_id or any(c not in "abcdefghijklmnopqrstuvwxyz0123456789-" for c in case_id):
            parser.error("case IDs must be lowercase filename-safe names")
    if len({target["id"] for target in targets}) != len(targets):
        parser.error("case IDs must be unique")
    asyncio.run(
        capture(
            targets,
            args.output,
            page_only=args.page_only,
            policy_page=args.policy_page,
            selected_page=args.selected_page,
            robots_only=args.robots_only,
            openapi_only=args.openapi_only,
            browser_pair=args.browser_pair,
            no_redirects=args.no_redirects,
            browser_max_requests=args.browser_max_requests,
        )
    )


if __name__ == "__main__":
    main()
