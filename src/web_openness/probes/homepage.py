from web_openness.models import Confidence, Evidence, Observation, ObservationOutcome, ProbeError
from web_openness.probes.base import ProbeContext, evidence_from_fetch, observation
from web_openness.probes.provider_signals import challenge_actions
from web_openness.probes.robots import policy_allows


class HomepageProbe:
    name = "homepage"

    async def collect(self, context: ProbeContext) -> dict[str, Observation]:
        if not policy_allows(context, context.page_url):
            return _unavailable_homepage(
                "skipped because crawler policy was not affirmatively allowed",
                outcome=ObservationOutcome.SKIPPED,
            )

        url = context.page_url
        result = await context.client.get(url)
        context.shared["homepage_response"] = result
        # A challenge can have status 200 or 202. Preserve the response, not
        # its interstitial as publisher HTML, and don't re-fetch it below.
        challenged = challenge_actions(result) != []
        context.shared["homepage_challenged"] = challenged
        evidence = [evidence_from_fetch(result)]
        if result.error is not None:
            context.errors.append(ProbeError(probe=self.name, message=result.error))
            return _unavailable_homepage("homepage fetch failed", evidence=evidence)

        status = result.status_code
        accessible = status is not None and 200 <= status < 400
        context.shared["homepage_evidence"] = evidence[0]
        content_type = result.headers.get("content-type", "").split(";", 1)[0].strip().lower()
        if (
            status is not None
            and 200 <= status < 300
            and not challenged
            and content_type in {"text/html", "application/xhtml+xml"}
        ):
            context.shared["homepage_html"] = result.text
            if result.truncated:
                context.errors.append(
                    ProbeError(
                        probe=self.name,
                        message="homepage HTML was truncated at the response-size limit",
                    )
                )

        return {
            "human.homepage_accessible": observation(
                accessible,
                confidence=Confidence.CONFIRMED,
                score=1.0,
                method="HTTP response status; browser validation not yet applied",
                evidence=evidence,
            ),
            "human.homepage_status": observation(
                status,
                confidence=Confidence.CONFIRMED,
                score=1.0,
                method="HTTP status",
                evidence=evidence,
            ),
            "human.homepage_final_url": observation(
                result.final_url,
                confidence=Confidence.CONFIRMED,
                score=1.0,
                method="HTTP redirect resolution",
                evidence=evidence,
            ),
            "human.homepage_content_type": observation(
                result.headers.get("content-type"),
                confidence=(
                    Confidence.CONFIRMED
                    if result.headers.get("content-type") is not None
                    else Confidence.NO_EVIDENCE
                ),
                score=1.0,
                method="HTTP response header",
                evidence=evidence,
            ),
        }


HOMEPAGE_KEYS = (
    "human.homepage_accessible",
    "human.homepage_status",
    "human.homepage_final_url",
    "human.homepage_content_type",
)


def _unavailable_homepage(
    method: str,
    *,
    evidence: list[Evidence] | None = None,
    outcome: ObservationOutcome = ObservationOutcome.ERROR,
) -> dict[str, Observation]:
    return {
        key: observation(
            None,
            confidence=Confidence.UNKNOWN,
            score=0.0,
            method=method,
            evidence=evidence,
            outcome=outcome,
        )
        for key in HOMEPAGE_KEYS
    }
