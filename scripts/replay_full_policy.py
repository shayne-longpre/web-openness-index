"""Score complete, pinned archival policy texts. All network requests are mocked."""

import argparse
import asyncio
import hashlib
import json
from collections import Counter
from html import escape
from pathlib import Path
from typing import Any
from urllib.parse import urldefrag, urlsplit
from xml.etree.ElementTree import fromstring
from zipfile import ZipFile

import httpx

from web_openness.config import ScanConfig
from web_openness.pipeline import Scanner
from web_openness.probes import HomepageProbe, PolicySignalsProbe, RobotsProbe
from web_openness.probes.policy_signals import MAX_DOCUMENT_TEXT_CHARS

ROOT = Path(__file__).resolve().parents[1]
LABELS = ROOT / "validation/full-policy-panel.json"
FIELDS = ("scraping", "ai")


def digest(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


async def read_policy(
    url: str, body: bytes, *, witness_audit: bool = False, reader: str = "baseline"
) -> dict[str, dict[str, Any]]:
    """Use the fetched policy's exact bytes, not HTML reconstructed from its lines."""
    if not body or len(body.decode("utf-8")) >= MAX_DOCUMENT_TEXT_CHARS:
        raise ValueError("empty/oversized policy; cannot assert complete analysis")
    if reader != "baseline":
        from policy_passages import (
            read_passages,
        )  # An offline experiment, not a scanner dependency.

        if reader not in {"passage", "fallback", "ai-fallback"}:
            raise ValueError("unknown policy reader")
        result = (
            await read_policy(url, body, witness_audit=witness_audit)
            if reader in {"fallback", "ai-fallback"}
            else {f: {"outcome": "no_evidence", "rules": []} for f in FIELDS}
        )
        missing = {f for f in FIELDS if result[f]["outcome"] == "no_evidence"}
        if reader == "ai-fallback":
            missing &= {"ai"}  # Keep the existing scraping reader unchanged.
        for finding in read_passages(body.decode(), url):
            if finding.field not in missing:
                continue
            row = result[finding.field]
            row["outcome"] = "observed"
            row["rules"].append(
                {
                    "id": f"explicit_{finding.field}_passage",
                    "qualified": finding.condition is not None,
                    "witness": finding.witness,
                    # Locate the evidence without publishing the third-party passages.
                    "source_ranges": {
                        k: [index, index + len(s)]
                        for k in ("actor", "activity", "material", "condition")
                        if (s := getattr(finding, k))
                        and (index := finding.passage.lower().find(s.lower())) >= 0
                    },
                }
            )
        return result
    # A fragment identifies a place in the source; HTTP never sends it to the host.
    request_url = urldefrag(url).url
    origin = "https://" + urlsplit(url).netloc
    home = origin + "/__offline_policy_index__/"
    robots = origin + "/robots.txt"
    routes = {
        robots: ("text/plain", b"User-agent: *\nAllow: /\n"),
        home: ("text/html", f'<a href="{escape(url, quote=True)}">Terms of Use</a>'.encode()),
        request_url: ("text/plain; charset=utf-8", body),
    }
    attempts: list[str] = []

    def respond(request: httpx.Request) -> httpx.Response:
        target = str(request.url)
        attempts.append(target)
        mime, data = routes[target]  # Unknown or repeated paths invalidate the replay.
        return httpx.Response(200, headers={"content-type": mime}, content=data)

    snapshot = await Scanner(
        ScanConfig(
            page_mode=True,
            request_delay_seconds=0,
            request_budget=4,
            transient_retry_limit=0,
            politeness_db_path=None,
        ),
        probes=(RobotsProbe(), HomepageProbe(), PolicySignalsProbe()),
        transport=httpx.MockTransport(respond),
    ).scan(home)
    if snapshot.errors or attempts != [robots, home, request_url]:
        raise ValueError(f"invalid replay: {url}, {attempts}, {snapshot.errors}")
    result = {}
    for field in FIELDS:
        obs = snapshot.observations[f"legal.{field}_restrictions"]
        if obs.outcome not in {"observed", "no_evidence"}:
            raise ValueError(f"inconclusive measurement: {url} {field}: {obs.outcome}")
        decls = (obs.value or {}).get("declarations", [])
        if bool(decls) != (obs.outcome == "observed") or any(
            d["source_url"] != request_url for d in decls
        ):
            raise ValueError(f"rule not attributed to tested policy: {url}")
        result[field] = {
            "outcome": str(obs.outcome),
            "rules": [
                {
                    "id": d["rule"],
                    "qualified": "qualifying language" in d.get("detail", ""),
                    **(
                        {"witness": d.get("sentence_sha256") or d.get("passage_sha256")}
                        if witness_audit
                        else {}
                    ),
                }
                for d in decls
            ],
        }
    return result


def rules(observation: dict[str, Any], *, qualified: bool) -> set[str]:
    return {r["id"] for r in observation["rules"] if r["qualified"] or not qualified}


def comparison(
    label: str,
    document: dict[str, Any],
    spans: list[dict[str, Any]],
    *,
    exact_qualification: bool = False,
) -> dict[str, Any]:
    supported: set[str] = set()

    def matching_rules(obs: dict[str, Any]) -> set[str]:
        if exact_qualification and label == "restriction":
            return {r["id"] for r in obs["rules"] if not r["qualified"]}
        return rules(obs, qualified=label == "qualified")

    whole_rules = matching_rules(document)
    if label == "incomparable":
        document_match = span_match = None
        result = "unscored"
    elif label in {"no_explicit", "different_actor", "explicit_grant"}:
        document_match = span_match = document["outcome"] == "no_evidence"
        result = "correct_abstention" if document_match else "false_positive"
        if label == "explicit_grant" and document_match:
            result = "grant_not_misread_as_restriction"  # The probe does not detect permission.
    elif label in {"restriction", "qualified"}:
        document_match = bool(whole_rules)
        for span in spans:
            supported |= whole_rules & matching_rules(span)
        span_match = bool(supported)
        if span_match:
            result = "span_supported_positive"
        elif document_match:
            result = "document_positive_only"
        elif document["outcome"] == "observed":
            result = "qualification_missed"
        else:
            result = "restriction_missed"
    else:
        raise ValueError(f"unknown label: {label}")
    return {
        "expected": label,
        **document,
        "whole_document_match": document_match,
        "span_supported_match": span_match,
        "supported_rules": sorted(supported),
        "result": result,
    }


def shared_witnesses(label: str, whole: dict, spans: list[dict]) -> list[str]:
    """The same rule, normalized source passage and qualification must recur in isolation."""

    def keys(obs: dict) -> set[tuple[str, str]]:
        return {
            (r["id"], r["witness"])
            for r in obs["rules"]
            if r.get("witness") and r["qualified"] == (label == "qualified")
        }

    return sorted({h for span in spans for _, h in keys(span) & keys(whole)})


async def replay(
    archive: Path, labels: Path = LABELS, *, witness_audit: bool = False, reader: str = "baseline"
) -> dict[str, Any]:
    manifest = json.loads(labels.read_bytes())
    with archive.open("rb") as source:
        archive_hash = hashlib.file_digest(source, "sha256").hexdigest()
    if archive_hash != manifest["source"]["archive_sha256"]:
        raise ValueError("unexpected policy archive digest")
    rows = []
    split_by_operator: dict[str, str] = {}
    files = ROOT / "src/web_openness/probes"
    implementation = {
        f: digest((files / f).read_bytes()) for f in manifest["protocol"]["collector"]
    }
    baseline_matches = implementation == manifest["protocol"]["collector"]
    with ZipFile(archive) as bundle:
        for case in manifest["cases"]:
            if case["operator"] in split_by_operator:
                raise ValueError("operator is not disjoint")
            split_by_operator[case["operator"]] = case["split"]
            member = bundle.read(f"tos/{case['id']}.txt")
            if digest(member) != case["sha256"]:
                raise ValueError("source version mismatch")
            whole = await read_policy(
                case["url"], member, witness_audit=witness_audit, reader=reader
            )
            lines = member.decode().splitlines()
            fields: dict[str, Any] = {}
            for field in FIELDS:
                label, spans = case[field]
                focused = []
                for first, last in spans:
                    if not 1 <= first <= last <= len(lines):
                        raise ValueError(f"bad source lines: {case['id']}")
                    if label in {"restriction", "qualified"}:
                        sub = "\n".join(lines[first - 1 : last]).encode()
                        focused.append(
                            (
                                await read_policy(
                                    case["url"], sub, witness_audit=witness_audit, reader=reader
                                )
                            )[field]
                        )
                fields[field] = comparison(
                    label,
                    whole[field],
                    focused,
                    exact_qualification=manifest["protocol"].get("exact_qualification", False),
                )
                if witness_audit and label in {"restriction", "qualified"}:
                    fields[field]["shared_witnesses"] = shared_witnesses(
                        label, whole[field], focused
                    )
            rows.append(
                {
                    "id": case["id"],
                    "split": case["split"],
                    "body_bytes": len(member),
                    "body_lines": len(lines),
                    "fields": fields,
                }
            )
    totals: dict[str, dict[str, Any]] = {}
    for split in sorted(set(split_by_operator.values())):
        totals[split] = {}
        for field in FIELDS:
            selected = [r["fields"][field] for r in rows if r["split"] == split]
            totals[split][field] = {
                "docs": len(selected),
                "scored": sum(v["result"] != "unscored" for v in selected),
                "whole_document_matches": sum(v["whole_document_match"] is True for v in selected),
                "span_supported_matches": sum(v["span_supported_match"] is True for v in selected),
                "outcomes": dict(sorted(Counter(v["result"] for v in selected).items())),
            }
    return {
        "mode": (
            "offline_complete_archive_text_through_linked_policy_probe"
            if reader == "baseline"
            else "offline_archive_policy_reader_trial"
        ),
        **(
            {
                "reader": reader,
                "baseline_matches_manifest": baseline_matches,
                "trial_sha256": {
                    path: digest((ROOT / path).read_bytes())
                    for path in ("scripts/policy_passages.py", "scripts/replay_full_policy.py")
                },
            }
            if reader != "baseline"
            else {}
        ),
        "live_requests": 0,
        "archive_sha256": archive_hash,
        "labels_sha256": digest(labels.read_bytes()),
        "implementation_sha256": implementation,
        "same_as_frozen_implementation": baseline_matches if reader == "baseline" else None,
        "summary": totals,
        "cases": rows,
    }


def blank_review_form(labels: Path = LABELS) -> dict[str, Any]:
    """Export no expected outcomes, selected lines, other reviewer's notes or predictions."""
    panel = json.loads(labels.read_bytes())
    return {
        "instructions": (
            "Read the entire listed archive member independently. Mark each field using "
            "restriction, qualified, explicit_grant, no_explicit, different_actor, mixed, "
            "ambiguous, or incomparable. Never code silence as a grant. Record all relevant "
            "1-based inclusive line spans including exceptions, actor, material, activity, "
            "and whether this is the intended policy. Check version before outside references. "
            "Do not consult model outputs, the benchmark key or the other reviewer's sheet."
        ),
        **{key: panel["source"][key] for key in ("archive", "dataset") if key in panel["source"]},
        "archive_sha256": panel["source"]["archive_sha256"],
        "reviewer": None,
        "reviewed_at": None,
        "cases": [
            {
                "member": f"tos/{c['id']}.txt",
                "sha256": c["sha256"],
                "document_scope": None,
                "fields": {
                    f: {
                        "meaning": None,
                        "spans": [],
                        "actor": None,
                        "material": None,
                        "activity": None,
                        "exception": None,
                    }
                    for f in FIELDS
                },
            }
            for c in sorted(panel["cases"], key=lambda c: c["sha256"])
        ],
    }


async def prior_grant_control(fixture: Path) -> dict[str, Any]:
    """Separate pre-existing PLOS grant control; never add it to the full-document panel."""
    original = json.loads((ROOT / "validation/publisher-policy-replay.json").read_bytes())
    case = next(c for c in original["cases"] if c["id"] == "plos-tdm")
    body = fixture.read_bytes()
    if digest(body) != case["body_sha256"] or case["expect"] != {"scraping": "positive_permission"}:
        raise ValueError("unexpected original grant-control fixture/label")
    element = fromstring(body)
    if element.tag != "p" or len(element) or not element.text:
        raise ValueError("expected the original single-paragraph controlled excerpt")
    text = element.text.encode()
    actual = (await read_policy(case["source"], text))["scraping"]
    return {
        "mode": "prior_labeled_excerpt_plaintext_control_not_panel_member",
        "live_requests": 0,
        "source": case["source"],
        "original_html_sha256": digest(body),
        "plaintext_sha256": digest(text),
        "result": {
            "expected": "explicit_grant",
            **actual,
            "result": comparison("explicit_grant", actual, [])["result"],
        },
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_mutually_exclusive_group(required=True)
    actions.add_argument("--archive", type=Path)
    actions.add_argument("--blank-review-form", action="store_true")
    actions.add_argument("--prior-grant-control", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--labels", type=Path, default=LABELS)
    parser.add_argument(
        "--reader",
        choices=["baseline", "passage", "fallback", "ai-fallback"],
        default="baseline",
        help="offline experiment only: passage rules alone, or only when baseline found nothing",
    )
    parser.add_argument(
        "--witness-audit",
        action="store_true",
        help="also compare source passage hashes, not just rule IDs",
    )
    args = parser.parse_args()
    if args.blank_review_form:
        report = blank_review_form(args.labels)
    elif args.prior_grant_control:
        report = asyncio.run(prior_grant_control(args.prior_grant_control))
    else:
        report = asyncio.run(
            replay(args.archive, args.labels, witness_audit=args.witness_audit, reader=args.reader)
        )
    with args.output.open("x", encoding="utf-8") as f:
        f.write(json.dumps(report, indent=2) + "\n")
    print(
        json.dumps(
            report.get("summary", report.get("mode", "Unlabeled review form created.")), indent=2
        )
    )
