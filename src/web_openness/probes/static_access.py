"""Additional evidence from the existing page and robots responses. No I/O."""

from web_openness.agent_access import agent_access
from web_openness.agent_card import parse_agent_card
from web_openness.client import FetchResult
from web_openness.models import Confidence, Observation, ObservationOutcome
from web_openness.probes.base import ProbeContext, evidence_from_fetch, observation
from web_openness.reader_access import reader_access
from web_openness.reuse_access import reuse_access


def _unavailable(reason: str, source: FetchResult | None = None) -> Observation:
    return observation(
        None,
        confidence=Confidence.UNKNOWN,
        score=0,
        method=reason,
        outcome=ObservationOutcome.ERROR if source else ObservationOutcome.SKIPPED,
        evidence=[evidence_from_fetch(source)] if source else [],
    )


class StaticAccessProbe:
    name = "static_access"

    async def collect(self, context: ProbeContext) -> dict[str, Observation]:
        response = context.shared.get("homepage_response")
        page = response if isinstance(response, FetchResult) else None
        rules = context.shared.get("robots_response")
        robots = (
            rules if isinstance(rules, FetchResult) and "robots_policy" in context.shared else None
        )
        html = context.shared.get("homepage_html")
        unavailable = _unavailable("no complete, unchallenged HTML", page)
        if page and (page.error or context.shared.get("homepage_challenged")):
            page = None
        if not (page and page.status_code == 200 and not page.truncated and isinstance(html, str)):
            html = ""
        reader = agent = unavailable
        if page and html:
            value = reader_access(html, page.final_url or context.page_url)
            if any(value[k] != "unknown" for k in ("prose", "free_declaration", "notice")):
                reader = observation(
                    value,
                    confidence=Confidence.POSSIBLE,
                    score=0.5,
                    method="article paragraphs, free declaration and notices; not completeness",
                    evidence=[evidence_from_fetch(page)],
                )
            else:
                reader = _unavailable("article markup exceeded limits or was ambiguous", page)
        if page and (html or page.status_code in (401, 402)):
            hints = agent_access(html, page.headers)
            if not html:
                hints["incomplete"] = True  # Only response headers were eligible.
                hints["webmcp_forms"] = hints["webmcp_autosubmit"] = None
            observed = bool(hints["discovery"] or hints["webmcp_forms"])
            if observed or not hints["incomplete"]:
                agent = observation(
                    hints,
                    confidence=Confidence.CONFIRMED if observed else Confidence.NO_EVIDENCE,
                    score=1,
                    method="advertised links and declarative WebMCP forms; not availability",
                    evidence=[evidence_from_fetch(page)],
                )
            else:
                agent = _unavailable("agent declarations could not be fully checked", page)
        elif (
            page
            and page.status_code == 200
            and not page.truncated
            and page.headers.get("content-type", "").partition(";")[0].lower().strip()
            == "application/json"
        ):
            # Only inspect an already selected JSON response. Never follow a card or a skill.
            if card := parse_agent_card(page.body):
                agent = observation(
                    {"a2a_card": card},
                    confidence=Confidence.CONFIRMED,
                    score=1,
                    method="A2A skills and security declarations; no endpoint tested",
                    evidence=[evidence_from_fetch(page)],
                )
            else:
                agent = _unavailable("JSON response is not a recognized A2A card", page)

        terms = page if page and (html or page.status_code == 402) else None
        sources = [source for source in (robots, terms) if source]
        reuse = _unavailable("neither rules nor a usable page response available")
        if sources:
            terms_html = html
            if (
                terms
                and terms.status_code == 402
                and not terms.truncated
                and terms.headers.get("content-type", "").partition(";")[0].strip().lower()
                == "text/html"
            ):
                terms_html = terms.text
            findings = reuse_access(
                terms_html,
                terms.headers if terms else {},
                robots.text if robots and robots.status_code == 200 else "",
                terms.status_code if terms else None,
            )
            reuse = observation(
                findings,
                confidence=Confidence.CONFIRMED if findings else Confidence.NO_EVIDENCE,
                score=1,
                method="use, license and price clues on cited responses; not permission",
                evidence=[evidence_from_fetch(source) for source in sources],
            )
        return {
            "human.article_evidence": reader,
            "agent.access_declarations": agent,
            "crawler.reuse_declarations": reuse,
        }
