"""Check one advertised description, never an API operation or a remote reference."""

import re
from urllib.parse import urlsplit

from web_openness.agent_json import read_descriptor
from web_openness.client import RequestBudgetExceeded
from web_openness.models import Confidence, Evidence, Observation, ObservationOutcome
from web_openness.probes.base import ProbeContext, evidence_from_fetch, observation
from web_openness.probes.provider_signals import challenge_actions
from web_openness.probes.robots import policy_allows


def _parse_spec(body: bytes) -> dict[str, object] | None:
    data = read_descriptor(body)
    if not isinstance(data, dict) or not isinstance(info := data.get("info"), dict):
        return None
    if not all(isinstance(info.get(k), str) and info[k].strip() for k in ("title", "version")):
        return None
    version = data.get("openapi")
    if isinstance(version, str) and re.fullmatch(r"3\.\d+\.\d+(?:[-+][\w.-]+)?", version):
        keys = ("paths",) if version.startswith("3.0.") else ("paths", "webhooks", "components")
        return data if any(isinstance(data.get(k), dict) for k in keys) else None
    return data if data.get("swagger") == "2.0" and isinstance(data.get("paths"), dict) else None


def recognizable_spec(body: bytes) -> bool:
    try:
        return _parse_spec(body) is not None
    except (ValueError, RecursionError):
        return False


def _security(value: object) -> str | None:
    # Alternatives are ORed; an empty object and an empty array mean different things.
    if not isinstance(value, list):
        return None
    if not value:
        return "empty"
    for alternative in value:
        if not isinstance(alternative, dict) or not all(
            name.strip() and isinstance(scopes, list) and all(isinstance(s, str) for s in scopes)
            for name, scopes in alternative.items()
        ):
            return None
    return "anonymous_option" if {} in value else "scheme_required"


def _operation_security(operation: object, version: str, inherited: str | None) -> str | None:
    if not isinstance(operation, dict) or "$ref" in operation:
        return None
    # Responses became optional in 3.1; requiring them there would miss valid operations.
    if (version.startswith(("2.", "3.0.")) or "responses" in operation) and (
        not isinstance(operation.get("responses"), dict) or not operation["responses"]
    ):
        return None
    security = _security(operation["security"]) if "security" in operation else inherited
    return None if version == "2.0" and security == "anonymous_option" else security


def _operations(spec: dict[str, object]) -> dict[str, object] | None:
    """Count inline declarations only. Neither methods nor security prove runtime behavior."""
    paths = spec.get("paths", {})
    if not isinstance(paths, dict):
        return None
    counts = {
        group: dict.fromkeys(("scheme_required", "anonymous_option", "empty", "unspecified"), 0)
        for group in ("get_head", "post_put_patch_delete", "other")
    }
    inherited = _security(spec["security"]) if "security" in spec else "unspecified"
    version = str(spec.get("openapi", "2.0"))
    # A version marker can identify a description without defining familiar semantics.
    if "openapi" in spec and (
        "swagger" in spec or not version.startswith(("3.0.", "3.1.", "3.2."))
    ):
        return None
    methods = {"get", "head", "post", "put", "patch", "delete", "options"}
    if version.startswith("3."):
        methods.add("trace")
    if version.startswith("3.2."):
        methods.add("query")
    incomplete = False
    for path, item in paths.items():
        if path.startswith("x-"):
            continue
        if not path.startswith("/") or not isinstance(item, dict) or "$ref" in item:
            incomplete = True
            continue
        if any(
            k not in methods
            and not k.startswith("x-")
            and k not in {"parameters", "summary", "description", "servers", "additionalOperations"}
            for k in item
        ):
            incomplete = True
        entries = [(m, item[m]) for m in methods if m in item]
        if "additionalOperations" in item:
            extra = item["additionalOperations"]
            if version.startswith("3.2.") and isinstance(extra, dict):
                for verb, op in extra.items():
                    if verb.lower() in methods or not re.fullmatch(
                        r"[!#$%&'*+.^_`|~0-9A-Za-z-]+", verb
                    ):
                        incomplete = True
                    else:
                        entries.append(("other", op))
            else:
                incomplete = True
        for method, operation in entries:
            security = _operation_security(operation, version, inherited)
            if security is None:
                incomplete = True
                continue
            group = "other"
            if method in {"get", "head"}:
                group = "get_head"
            elif method in {"post", "put", "patch", "delete"}:
                group = "post_put_patch_delete"
            counts[group][security] += 1
    if incomplete and not any(sum(row.values()) for row in counts.values()):
        return None
    return {**counts, "incomplete": incomplete}


class OpenAPIProbe:
    name = "openapi"

    async def collect(self, context: ProbeContext) -> dict[str, Observation]:
        source = context.shared.get("homepage_evidence")
        evidence = [source] if isinstance(source, Evidence) else []

        def result(
            value: object,
            confidence: Confidence,
            note: str,
            *,
            skipped: bool = False,
            operations: dict[str, object] | None = None,
        ) -> dict[str, Observation]:
            return {
                "agent.openapi": observation(
                    value,
                    confidence=confidence,
                    score=1.0 if value else 0.0,
                    method=note,
                    evidence=evidence,
                    outcome=ObservationOutcome.SKIPPED if skipped else None,
                ),
                "agent.api_operations": observation(
                    operations,
                    confidence=Confidence.CONFIRMED if operations else Confidence.UNKNOWN,
                    score=1.0 if operations else 0.0,
                    method=(
                        "inline OpenAPI methods by declared security; no actions or access tested"
                        if operations
                        else "no readable inline operation summary: " + note
                    ),
                    evidence=evidence,
                    outcome=ObservationOutcome.SKIPPED if skipped or value == [] else None,
                ),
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
            try:
                spec = _parse_spec(fetched.body)
            except (ValueError, RecursionError):
                if fetched.body.lstrip().startswith(b"{"):
                    return result(None, Confidence.UNKNOWN, "advertised JSON could not be parsed")
                spec = None
            if spec is not None:
                return result(
                    [fetched.final_url or url],
                    Confidence.CONFIRMED,
                    "advertised JSON OpenAPI document; no operation or reference fetched",
                    operations=_operations(spec),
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
