"""Check one advertised description, never an API operation or a remote reference."""

import json
import re
from urllib.parse import urlsplit

from web_openness.client import RequestBudgetExceeded
from web_openness.models import Confidence, Evidence, Observation, ObservationOutcome
from web_openness.probes.base import ProbeContext, evidence_from_fetch, observation
from web_openness.probes.provider_signals import challenge_actions
from web_openness.probes.robots import policy_allows


def recognizable_spec(body: bytes) -> bool:
    try:
        data = json.loads(body)
    except (ValueError, RecursionError):
        return False
    if not isinstance(data, dict) or not isinstance(info := data.get("info"), dict):
        return False
    if not all(isinstance(info.get(k), str) and info[k].strip() for k in ("title", "version")):
        return False
    version = data.get("openapi")
    if isinstance(version, str) and re.fullmatch(r"3\.\d+\.\d+(?:[-+][\w.-]+)?", version):
        return any(
            isinstance(data.get(k), dict)
            for k in (
                ("paths",) if version.startswith("3.0.") else ("paths", "webhooks", "components")
            )
        )
    return data.get("swagger") == "2.0" and isinstance(data.get("paths"), dict)


class OpenAPIProbe:
    name = "openapi"

    async def collect(self, context: ProbeContext) -> dict[str, Observation]:
        source = context.shared.get("homepage_evidence")
        evidence = [source] if isinstance(source, Evidence) else []

        def result(
            value: object, confidence: Confidence, note: str, *, skipped: bool = False
        ) -> dict[str, Observation]:
            return {
                "agent.openapi": observation(
                    value,
                    confidence=confidence,
                    score=1.0 if value else 0.0,
                    method=note,
                    evidence=evidence,
                    outcome=ObservationOutcome.SKIPPED if skipped else None,
                )
            }

        links = context.shared.get("openapi_candidates")
        if not isinstance(links, list):
            return result(
                None, Confidence.UNKNOWN, "source HTML unavailable or incomplete", skipped=True
            )
        if not links:
            return result(
                [], Confidence.NO_EVIDENCE, "no advertised OpenAPI candidate in checked HTML"
            )
        for url in links:
            if policy_allows(context, url):
                break
        else:
            return result(
                None, Confidence.UNKNOWN, "no permitted same-origin description", skipped=True
            )
        try:
            fetched = await context.client.get(url)
        except RequestBudgetExceeded:
            return result(
                None, Confidence.UNKNOWN, "description outside request budget", skipped=True
            )
        evidence.append(evidence_from_fetch(fetched))
        if challenge_actions(fetched) != []:
            return result(None, Confidence.UNKNOWN, "challenged or ambiguous description response")
        if fetched.error or fetched.truncated or fetched.status_code not in {200, 404, 410}:
            return result(None, Confidence.UNKNOWN, "advertised description could not be checked")
        if fetched.status_code == 200:
            if recognizable_spec(fetched.body):
                return result(
                    [fetched.final_url or url],
                    Confidence.CONFIRMED,
                    "advertised JSON OpenAPI document; no operation or reference fetched",
                )
            if (
                "yaml" in fetched.headers.get("content-type", "").lower()
                or urlsplit(fetched.final_url or url).path.lower().endswith((".yaml", ".yml"))
                or re.search(rb"(?m)^\s*(?:openapi|swagger)\s*:", fetched.body[:4096])
            ):
                return result(None, Confidence.UNKNOWN, "YAML representation not verified")
        if len(links) > 1:
            return result(
                None,
                Confidence.UNKNOWN,
                "chosen candidate not verified; other advertised descriptions unchecked",
            )
        return result(
            [],
            Confidence.NO_EVIDENCE,
            "chosen candidate was missing or not a recognizable JSON description",
        )
